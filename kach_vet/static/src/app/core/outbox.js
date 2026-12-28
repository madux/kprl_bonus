/** @odoo-module **/
// Reads fall back to what is on the device; routine writes wait in an outbox until there is a connection
// (plan "Offline sync").
import { reactive } from "@odoo/owl";
import { ApiError, send, setOfflineLayer } from "./api";
import { store } from "./store";

const CACHED = /^\/(home|animals|farms|units|reminders|consultations|species|states|config|programmes)(\/|\?|$)/;
const SYNC_EVERY = 15 * 60 * 1000;
const RETRY_EVERY = 15 * 1000;
const SYNCED_KEY = "kach_vet_synced_at";

/** The writes that may wait: each is safe to send twice (idempotency key, client_uuid or one row per day). */
const QUEUEABLE = [
    { method: "POST", path: /^\/animals$/, label: (b) => `New animal: ${b.name}` },
    { method: "PATCH", path: /^\/animals\/\d+$/, label: (b) => `Changes to ${b.name}`, check: (path) => path },
    { method: "POST", path: /^\/animals\/\d+\/events$/, label: (b) => `Health record, ${b.date}` },
    { method: "POST", path: /^\/units\/\d+\/events$/, label: (b) => `Flock health record, ${b.date}` },
    { method: "POST", path: /^\/units\/\d+\/records$/, label: (b) => `Daily record, ${b.date}`, check: (path, b) => `${path}?date=${b.date}` },
    { method: "POST", path: /^\/reminders$/, label: (b) => `New reminder: ${b.name || b.date || ""}` },
    { method: "POST", path: /^\/reminders\/\d+\/(done|skip|snooze)$/, label: () => "Reminder update" },
];
const rule = (method, path) => QUEUEABLE.find((r) => r.method === method && r.path.test(path));

export const outbox = reactive({
    items: [],
    sent: 0, // bumps when queued changes reach the server, so screens can reload
    get waiting() {
        return this.items.filter((i) => i.status === "waiting").length;
    },
    get stuck() {
        return this.items.length - this.waiting;
    },
    async refresh() {
        this.items = await store.queue();
    },
});

const same = (a, b) => {
    const plain = (v) => (v === null || v === undefined || v === "" || v === 0 || v === false ? "" : String(isNaN(v) ? v : Number(v)));
    return plain(a) === plain(b);
};

/** Fields somebody else changed on the server since this change was made, and that differ from ours. */
function clashes(item, current) {
    if (!current) return [];
    return Object.keys(item.body).filter((key) => !["date", "client_uuid", "confirm"].includes(key) && key in current
        && !same(current[key], item.body[key]) && !(item.base && same(current[key], item.base[key])));
}

async function read(path, fetcher) {
    if (!CACHED.test(path)) return fetcher();
    let data;
    try {
        data = await fetcher();
        store.keep(path, data);
    } catch (error) {
        if (error.status !== 0 && error.status < 500) throw error;
        data = await store.answer(path);
        // a day that was never looked at has no record we know of; the form opens empty
        if (data === undefined && /\/records\?date=/.test(path)) data = null;
        if (data === undefined) throw error;
    }
    return overlay(path, data);
}

/** Show what is waiting to be sent on top of what the server said. */
async function overlay(path, data) {
    const items = (await store.queue()).filter((i) => i.status === "waiting");
    if (!items.length) return data;
    const [plain, query = ""] = path.split("?");
    const bodies = (p) => items.filter((i) => i.method === "POST" && i.path === p);
    const row = (i, extra) => ({ ...i.body, ...extra, id: "local-" + i.id, waiting: true });
    if (plain === "/animals" && !query.includes("archived") && !query.includes("cursor")) {
        return { ...data, items: [...bodies("/animals").map((i) => row(i, {})), ...data.items] };
    }
    if (/^\/(animals|units)\/\d+\/events$/.test(plain) && !query) {
        const added = bodies(plain).map((i) => row(i, { type_label: "Health record", product_name: i.body.product || null,
                                                        symptoms: [], files: [], editable: false }));
        return { ...data, items: [...added, ...data.items] };
    }
    if (/^\/units\/\d+\/records$/.test(plain)) {
        const queued = bodies(plain);
        if (query.startsWith("date=")) {
            const day = queued.find((i) => i.body.date === query.slice(5, 15));
            return day ? { ...data, ...day.body, waiting: true } : data;
        }
        if (!query) {
            const days = new Set(queued.map((i) => i.body.date));
            return { ...data, items: [...queued.map((i) => row(i, {})), ...data.items.filter((d) => !days.has(d.date))] };
        }
    }
    if (plain === "/reminders" || plain === "/home") {
        const closed = new Set(items.map((i) => (i.path.match(/^\/reminders\/(\d+)\//) || [])[1]).filter(Boolean).map(Number));
        const drop = (list) => (Array.isArray(list) ? list.filter((r) => !closed.has(r.id)) : list);
        return plain === "/reminders" ? { ...data, items: drop(data.items) } : { ...data, due: drop(data.due) };
    }
    return data;
}

async function write(method, path, body, key, sender) {
    try {
        const result = await sender();
        return result;
    } catch (error) {
        const found = rule(method, path);
        if (error.status !== 0 || !found) throw error;
        // screens pass their reactive form data, which the browser cannot store as it is
        const plain = JSON.parse(JSON.stringify(body));
        const item = { method, path, body: plain, key, status: "waiting", attempts: 0, next_at: 0, created_at: Date.now(), label: found.label(body) };
        if (found.check) {
            item.check = found.check(path, body);
            item.base = (await store.answer(item.check)) || null;
        }
        try {
            await store.add(item);
        } catch (failure) {
            if (failure?.name !== "QuotaExceededError") throw error; // say "offline", which is true
            throw new ApiError(0, { code: "storage_full", message: "Your phone storage is full, so this could not be saved." });
        }
        await outbox.refresh();
        return { queued: true, name: body.name, reminder: { date: body.date, time: "" }, next_date: null };
    }
}

let flushing = false;

async function sendQueued() {
    let delivered = 0;
    for (const item of await store.queue()) {
        if (item.status !== "waiting") continue;
        if (item.next_at > Date.now()) break; // keep the order the changes were made in
        try {
            if (item.check) {
                const current = await send("GET", item.check);
                const fields = clashes(item, current);
                if (fields.length) {
                    await store.put({ ...item, status: "conflict", server: current, fields });
                    continue;
                }
            }
            await send(item.method, item.path, item.body, item.key);
            await store.remove(item.id);
            delivered += 1;
        } catch (error) {
            if (error.status === 401) break; // signed out: the change waits for the next sign-in
            if (!error.status || error.status === 429 || error.status >= 500) {
                const attempts = item.attempts + 1;
                await store.put({ ...item, attempts, next_at: Date.now() + Math.min(2000 * 2 ** (attempts - 1), 300000) });
                break;
            }
            if (error.status === 409 && error.code !== "confirm_required") {
                await store.remove(item.id); // already on the server: its version stands
                delivered += 1;
            } else {
                await store.put({ ...item, status: error.code === "confirm_required" ? "confirm" : "failed", message: error.message });
            }
        }
    }
    await outbox.refresh();
    if (delivered) outbox.sent += 1;
}

export async function flush() {
    if (flushing || !navigator.onLine) return;
    flushing = true;
    try {
        // one tab at a time, where the browser can say so
        if (navigator.locks) await navigator.locks.request("kach_vet_outbox", sendQueued);
        else await sendQueued();
    } finally {
        flushing = false;
    }
}

/** What the person decides about a change that could not be sent. */
export async function resolve(item, choice) {
    if (choice === "discard") await store.remove(item.id);
    else {
        const body = choice === "confirm" ? { ...item.body, confirm: true } : item.body;
        // "mine" has now seen the server's version, so only a newer change would clash again
        await store.put({ ...item, body, base: item.server || item.base, status: "waiting", attempts: 0, next_at: 0 });
    }
    await outbox.refresh();
    await flush();
}

/** Keep the person's own lists on the device up to date. */
async function download() {
    const since = localStorage.getItem(SYNCED_KEY) || "";
    const changes = await send("GET", "/sync?since=" + encodeURIComponent(since));
    if (!changes.changed) return;
    const paths = ["/home", "/animals?status=active&q=", "/farms", "/reminders?tab=upcoming", "/reminders/subjects", "/config", "/states"];
    for (const id of changes.animals) paths.push(`/animals/${id}`, `/animals/${id}/events`, `/animals/${id}/documents`);
    for (const id of changes.farms) paths.push(`/farms/${id}`);
    for (const id of changes.units) paths.push(`/units/${id}`, `/units/${id}/stats?days=30`, `/units/${id}/records`, `/units/${id}/events`);
    for (const id of changes.species) paths.push(`/species/${id}/products`, `/species/${id}/symptoms`, `/species/${id}/breeds`);
    for (const path of paths) await read(path, () => send("GET", path)).catch(() => {});
    for (const [kind, id] of changes.gone) await store.forget(`/${kind}/${id}`);
    localStorage.setItem(SYNCED_KEY, changes.server_time);
}

let last = 0;
let started = false;

export async function refreshNow(force = false) {
    if (!navigator.onLine || (!force && Date.now() - last < SYNC_EVERY)) return;
    last = Date.now();
    await download().catch(() => (last = 0));
}

/** Call whenever a person is signed in. */
export async function startSync(userId) {
    await store.own(userId);
    await outbox.refresh();
    last = 0;
    if (started) return flush().then(() => refreshNow());
    started = true;
    const tick = () => {
        if (document.visibilityState !== "visible") return;
        flush().then(() => refreshNow());
    };
    window.addEventListener("online", () => flush().then(() => refreshNow(true)));
    document.addEventListener("visibilitychange", tick);
    setInterval(tick, RETRY_EVERY);
    tick();
}

/** Signing out empties the device. */
export async function clearDevice() {
    await store.clear();
    localStorage.removeItem("kach_vet_user");
    await outbox.refresh();
}

setOfflineLayer({ read, write });
