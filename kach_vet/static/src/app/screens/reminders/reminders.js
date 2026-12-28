/** @odoo-module **/
// Reminders (plan S15, S16) and the notification inbox (S24).
import { Component, useState } from "@odoo/owl";
import { KachVetIcon } from "../../../shared/kach_vet_icons";
import { Button, EmptyState, ErrorState, Segmented, Sheet, Skeleton, TextField } from "../../components/components";
import { api } from "../../core/api";
import { inbox } from "../../core/live";
import { router, registerRoute } from "../../core/router";
import { toasts } from "../../core/state";
import { Confirm, day, today, uuid } from "../animals/animals";

const PARTS = { KachVetIcon, Button, EmptyState, ErrorState, Segmented, Sheet, Skeleton, TextField, Confirm };
const TYPES = [["vaccination", "Vaccination", "shield"], ["deworming", "Deworming", "repeat"], ["medication", "Medication", "plus"],
               ["follow_up", "Follow-up", "send"], ["appointment", "Appointment", "calendar"], ["weighing", "Weighing", "scale"],
               ["care", "Care activity", "check"], ["other", "Custom", "clock"]];
const REPEATS = [["none", "Never"], ["daily", "Daily"], ["weekly", "Weekly"], ["monthly", "Monthly"], ["every_n", "Every N days"]];
const OFFSETS = [["remind_at_time", "At the time"], ["remind_1h", "1 hour before"], ["remind_1d", "1 day before"], ["remind_3d", "3 days before"]];
const SNOOZES = [["1h", "1 hour"], ["tomorrow", "Tomorrow, 07:00"], ["3days", "In 3 days"]];
const SWIPE = 80;

const typeRow = (key) => TYPES.find((t) => t[0] === key) || TYPES[TYPES.length - 1];
const addDays = (iso, n) => {
    const date = new Date(iso + "T00:00:00");
    date.setDate(date.getDate() + n);
    return date.toLocaleDateString("en-CA");
};
const longDay = (iso) => new Date(iso + "T00:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });

/** One reminder. Swipe right for done, left to snooze; the buttons do the same. */
class ReminderRow extends Component {
    static template = "kach_vet.ReminderRow";
    static components = { KachVetIcon };
    static props = { item: Object, leaving: Boolean, onOpen: Function, onDone: Function, onSnooze: Function };
    setup() {
        this.day = day;
        this.state = useState({ dx: 0, dragging: false });
        this.start = null;
        this.moved = false;
    }
    get icon() {
        return typeRow(this.props.item.type)[2];
    }
    get open() {
        return ["scheduled", "sent"].includes(this.props.item.state);
    }
    down(ev) {
        if (!this.open || ev.pointerType === "mouse" || ev.target.closest(".kach_vet_swipe_action")) return;
        this.start = { x: ev.clientX, y: ev.clientY };
        this.moved = false;
    }
    move(ev) {
        if (!this.start) return;
        const dx = ev.clientX - this.start.x;
        if (!this.state.dragging) {
            if (Math.abs(dx) < 10 || Math.abs(dx) < Math.abs(ev.clientY - this.start.y)) return;
            this.state.dragging = true;
            this.moved = true;
            ev.currentTarget.setPointerCapture(ev.pointerId);
        }
        this.state.dx = Math.max(-140, Math.min(140, dx));
    }
    up() {
        const dx = this.state.dx;
        this.start = null;
        Object.assign(this.state, { dx: 0, dragging: false });
        if (dx > SWIPE) this.props.onDone(this.props.item);
        else if (dx < -SWIPE) this.props.onSnooze(this.props.item);
    }
    click() {
        if (!this.moved) this.props.onOpen(this.props.item);
        this.moved = false;
    }
}

class ReminderList extends Component {
    static template = "kach_vet.ReminderList";
    static components = { ...PARTS, ReminderRow };
    static props = ["*"];
    setup() {
        this.types = TYPES;
        this.snoozes = SNOOZES;
        this.minDate = addDays(today(), 1);
        const query = router.current.query;
        this.state = useState({
            tab: query.tab || "upcoming", type: "", subject: query.animal ? "a:" + query.animal : query.unit ? "u:" + query.unit : "",
            loading: true, error: null, items: [], cursor: null, overdue: 0, today: today(), subjects: { animals: [], units: [] },
            history: null, snooze: null, pickDate: "", leaving: null, busy: false,
        });
        this.load();
    }
    get tabs() {
        return [{ id: "upcoming", label: "Upcoming" }, { id: "overdue", label: this.state.overdue ? `Overdue (${this.state.overdue})` : "Overdue" },
                { id: "done", label: "Done" }];
    }
    query(cursor) {
        const params = new URLSearchParams({ tab: this.state.tab });
        if (this.state.type) params.set("type", this.state.type);
        const [kind, id] = this.state.subject.split(":");
        if (id) params.set(kind === "a" ? "animal_id" : "unit_id", id);
        if (cursor) params.set("cursor", cursor);
        return "/reminders?" + params;
    }
    async load() {
        this.state.error = null;
        const asked = this.query();
        try {
            const [data, subjects] = await Promise.all([api.get(asked), api.get("/reminders/subjects")]);
            if (asked !== this.query()) return; // the tab or filter changed while this was loading
            Object.assign(this.state, { items: data.items, cursor: data.next_cursor, overdue: data.overdue_count, today: data.today,
                                        subjects, loading: false, leaving: null });
        } catch (error) {
            this.state.error = error;
        }
    }
    async more() {
        const data = await api.get(this.query(this.state.cursor));
        this.state.items = this.state.items.concat(data.items);
        this.state.cursor = data.next_cursor;
    }
    pick(key, value) {
        this.state[key] = value;
        if (key === "tab") this.state.loading = true;
        this.load();
    }
    get groups() {
        const { items, tab, today: now } = this.state;
        if (tab !== "upcoming") return items.length ? [{ label: tab === "done" ? "Done" : "Overdue", items }] : [];
        const tomorrow = addDays(now, 1);
        const week = addDays(now, 7);
        const names = ["Today", "Tomorrow", "This week", "Later"];
        const buckets = [[], [], [], []];
        for (const item of items) {
            buckets[item.date <= now ? 0 : item.date === tomorrow ? 1 : item.date <= week ? 2 : 3].push(item);
        }
        return names.map((label, i) => ({ label, items: buckets[i] })).filter((g) => g.items.length);
    }
    open(item) {
        router.go("/reminders/" + item.id);
    }
    go(path) {
        router.go(path);
    }
    done(item) {
        if (item.can_save_history) this.state.history = item;
        else this.complete(item, "done");
    }
    async complete(item, action, body = {}) {
        if (this.state.busy) return;
        this.state.busy = true;
        try {
            const result = await api.post(`/reminders/${item.id}/${action}`, body, uuid());
            this.state.history = null;
            this.state.snooze = null;
            this.state.leaving = item.id;
            const text = result.queued ? "Saved on this phone. It will sync when you reconnect."
                : action === "snooze" ? `Moved to ${longDay(result.reminder.date)}, ${result.reminder.time}`
                : result.next_date ? `Done. Next: ${longDay(result.next_date)}` : action === "skip" ? "Skipped" : "Done";
            toasts.show(text, { type: "success" });
            await new Promise((resolve) => setTimeout(resolve, 250)); // let the row collapse
            await this.load();
        } catch (error) {
            toasts.show(error.message, { type: "error" });
        }
        this.state.busy = false;
    }
}

class ReminderForm extends Component {
    static template = "kach_vet.ReminderForm";
    static components = PARTS;
    static props = ["*"];
    setup() {
        this.types = TYPES;
        this.repeats = REPEATS;
        this.offsets = OFFSETS;
        this.minDate = today();
        this.id = Number(router.current.params.id) || null;
        const query = router.current.query;
        this.named = Boolean(this.id);
        this.clientUuid = uuid();
        this.state = useState({
            loading: true, loadError: null, busy: false, errors: {}, problem: "", ask: false, confirm: false, item: null,
            subjects: { animals: [], units: [] }, ends: "never",
            subject: query.animal ? "a:" + query.animal : query.unit ? "u:" + query.unit : "",
            form: { type: "vaccination", name: "", date: today(), time: "07:00", repeat: "none", repeat_every: "", repeat_until: "",
                    repeat_times: "", remind_at_time: true, remind_1h: false, remind_1d: true, remind_3d: false, sms: false, note: "" },
        });
        this.load();
    }
    async load() {
        this.state.loadError = null;
        try {
            this.state.subjects = await api.get("/reminders/subjects");
            if (this.id) {
                const item = await api.get("/reminders/" + this.id);
                for (const key in this.state.form) {
                    const value = item[key] ?? this.state.form[key];
                    this.state.form[key] = typeof this.state.form[key] === "string" ? String(value) : value;
                }
                this.state.item = item;
                this.state.subject = item.animal_id ? "a:" + item.animal_id : item.unit_id ? "u:" + item.unit_id : "";
                this.state.ends = item.repeat_until ? "date" : item.repeat_times ? "times" : "never";
            } else {
                this.suggest();
            }
            this.state.loading = false;
        } catch (error) {
            this.state.loadError = error;
        }
    }
    /** "Vaccination · Bingo", until the user types their own title. */
    suggest() {
        if (this.named) return;
        const [kind, id] = this.state.subject.split(":");
        const list = kind === "a" ? this.state.subjects.animals : this.state.subjects.units;
        const subject = list.find((s) => s.id === Number(id));
        this.state.form.name = [typeRow(this.state.form.type)[1], subject?.name].filter(Boolean).join(" · ");
    }
    rename(value) {
        this.named = true;
        this.state.form.name = value;
    }
    setType(value) {
        this.state.form.type = value;
        this.suggest();
    }
    setSubject(value) {
        this.state.subject = value;
        this.suggest();
    }
    get fixed() {
        return ["programme", "vet"].includes(this.state.item?.source);
    }
    get closed() {
        return this.state.item && !["scheduled", "sent"].includes(this.state.item.state);
    }
    get canSms() {
        return ["vaccination", "medication"].includes(this.state.form.type);
    }
    save(ev) {
        ev.preventDefault();
        if (this.fixed && this.state.item.series) this.state.ask = true;
        else this.send("one");
    }
    async send(scope) {
        this.state.ask = false;
        const [kind, id] = this.state.subject.split(":");
        const f = this.state.form;
        const body = {
            ...f, scope,
            animal_id: kind === "a" ? Number(id) : null, unit_id: kind === "u" ? Number(id) : null,
            repeat_until: this.state.ends === "date" ? f.repeat_until : "",
            repeat_times: this.state.ends === "times" ? f.repeat_times : "",
        };
        if (this.state.item) body.updated = this.state.item.updated;
        Object.assign(this.state, { busy: true, errors: {}, problem: "" });
        try {
            if (this.id) await api.patch("/reminders/" + this.id, body);
            else await api.post("/reminders", body, this.clientUuid);
            toasts.show("Reminder saved", { type: "success" });
            router.back("/reminders");
        } catch (error) {
            this.state.errors = error.fields;
            this.state.problem = error.message;
        }
        this.state.busy = false;
    }
    async remove() {
        try {
            await api.delete("/reminders/" + this.id);
            toasts.show("Reminder removed", { type: "success" });
            router.back("/reminders");
        } catch (error) {
            toasts.show(error.message, { type: "error" });
        }
    }
    go(path) {
        router.go(path);
    }
    reload() {
        Object.assign(this.state, { loading: true, problem: "" });
        this.load();
    }
}

const KIND_ICONS = { reminder: "clock", case: "send", content: "file", product: "shield", system: "info" };

class Inbox extends Component {
    static template = "kach_vet.Inbox";
    static components = PARTS;
    static props = ["*"];
    setup() {
        this.inbox = useState(inbox);
        this.state = useState({ loading: true, error: null, items: [], cursor: null });
        this.load();
    }
    async load() {
        this.state.error = null;
        try {
            const data = await api.get("/notifications");
            Object.assign(this.state, { items: data.items, cursor: data.next_cursor, loading: false });
        } catch (error) {
            this.state.error = error;
        }
    }
    async more() {
        const data = await api.get("/notifications?cursor=" + this.state.cursor);
        this.state.items = this.state.items.concat(data.items);
        this.state.cursor = data.next_cursor;
    }
    icon(item) {
        return KIND_ICONS[item.kind] || "info";
    }
    when(item) {
        const date = new Date(item.date);
        const options = date.toDateString() === new Date().toDateString() ? { hour: "2-digit", minute: "2-digit" } : { day: "numeric", month: "short" };
        return date.toLocaleString("en-GB", options);
    }
    get groups() {
        const start = new Date().setHours(0, 0, 0, 0);
        const groups = [["Today", []], ["This week", []], ["Earlier", []]];
        for (const item of this.state.items) {
            const at = new Date(item.date).getTime();
            groups[at >= start ? 0 : at >= start - 6 * 86400000 ? 1 : 2][1].push(item);
        }
        return groups.filter((g) => g[1].length);
    }
    async open(item) {
        if (!item.read) {
            item.read = true;
            api.post("/notifications/read", { ids: [item.id] }).then(() => this.inbox.refresh());
        }
        if (item.link) router.go(item.link);
    }
    async readAll() {
        await api.post("/notifications/read", { all: true });
        this.state.items.forEach((item) => (item.read = true));
        this.inbox.refresh();
    }
    go(path) {
        router.go(path);
    }
}

registerRoute("/reminders", { component: ReminderList, title: "Reminders", back: "/" });
registerRoute("/reminders/new", { component: ReminderForm, title: "Add reminder", back: "/reminders" });
registerRoute("/reminders/:id", { component: ReminderForm, title: "Reminder", back: "/reminders" });
registerRoute("/notifications", { component: Inbox, title: "Notifications", back: "/" });
