/** @odoo-module **/
// The professional dashboard (plan "/app/pro"): figures, queues and the case workspace.
import { Component, onMounted, onPatched, onWillPatch, onWillUnmount, useRef, useState } from "@odoo/owl";
import { KachVetIcon } from "../../../shared/kach_vet_icons";
import { Button, EmptyState, ErrorState, Segmented, Sheet, Skeleton, Switch, TextField } from "../../components/components";
import { api } from "../../core/api";
import { reducedMotion, useCountUp } from "../../core/motion";
import { router, registerRoute } from "../../core/router";
import { calls } from "../../core/calls";
import { session, toasts } from "../../core/state";
import { Confirm, uuid } from "../animals/animals";
import { when } from "../vet/vet";

const PARTS = { KachVetIcon, Button, EmptyState, ErrorState, Segmented, Sheet, Skeleton, Switch, TextField, Confirm };
const POLL_MS = 15000;
const ACCEPT = "image/jpeg,image/png,video/mp4,video/quicktime,video/webm,application/pdf";
const QUEUES = [
    { id: "new", label: "New", icon: "inbox", empty: "No unassigned cases in your queues" },
    { id: "mine", label: "Mine · active", icon: "user", empty: "You have no active cases" },
    { id: "awaiting", label: "Awaiting customer", icon: "clock", empty: "No case is waiting for a customer" },
    { id: "appointments", label: "Appointments", icon: "calendar", empty: "No upcoming appointments" },
    { id: "resolved", label: "Resolved (7 days)", icon: "check", empty: "Nothing resolved in the last 7 days" },
    { id: "all", label: "All cases", icon: "layers", empty: "No open cases", manager: true },
];
const URGENCY_ICON = { urgent: "alert", soon: "clock", routine: "info" };
const drafts = new Map(); // what was being typed, so looking at another case does not lose it

/** "25 min", "3 h 10 min", "2 days". */
export function span(ms) {
    const minutes = Math.max(0, Math.round(Math.abs(ms) / 60000));
    if (minutes < 60) return `${minutes} min`;
    const hours = Math.floor(minutes / 60);
    if (hours < 48) return minutes % 60 ? `${hours} h ${minutes % 60} min` : `${hours} h`;
    return `${Math.floor(hours / 24)} days`;
}

/** Calls `load` every 15 seconds while the page is in view. */
function usePolling(load) {
    let timer;
    onMounted(() => (timer = setInterval(() => document.visibilityState === "visible" && load(), POLL_MS)));
    onWillUnmount(() => clearInterval(timer));
}

function useWide(query) {
    const media = window.matchMedia(query);
    const state = useState({ on: media.matches });
    const change = () => (state.on = media.matches);
    onMounted(() => media.addEventListener("change", change));
    onWillUnmount(() => media.removeEventListener("change", change));
    return state;
}

/** Rows marked data-row slide to their new place instead of jumping. */
function useReorder(refName) {
    const root = useRef(refName);
    let before = new Map();
    const places = () => new Map([...(root.el?.querySelectorAll("[data-row]") || [])].map((el) => [el.dataset.row, el]));
    onWillPatch(() => (before = new Map([...places()].map(([id, el]) => [id, el.getBoundingClientRect().top]))));
    onPatched(() => {
        if (reducedMotion()) return;
        for (const [id, el] of places()) {
            const moved = before.has(id) ? before.get(id) - el.getBoundingClientRect().top : 0;
            if (Math.abs(moved) > 1) {
                el.animate([{ transform: `translateY(${moved}px)` }, { transform: "none" }], { duration: 280, easing: "cubic-bezier(.2,.8,.2,1)" });
            }
        }
    });
}

class Sla extends Component {
    static template = "kach_vet.ProSla";
    static components = { KachVetIcon };
    static props = { row: Object };
    get text() {
        const { sla, due } = this.props.row;
        if (sla === "met") return "Answered";
        const left = new Date(due) - new Date();
        return left < 0 ? `Late ${span(left)}` : `${span(left)} left`;
    }
}

class Figure extends Component {
    static template = "kach_vet.ProFigure";
    static props = { label: String, value: { type: [Number, String] }, danger: { type: Boolean, optional: true }, hint: { type: String, optional: true } };
    setup() {
        if (typeof this.props.value === "number" && Number.isInteger(this.props.value)) useCountUp("value", () => this.props.value);
    }
}

/** Full-screen photos: zoom, move around, and put two side by side. */
class Viewer extends Component {
    static template = "kach_vet.ProViewer";
    static components = { KachVetIcon };
    static props = { photos: Array, start: Number, onClose: Function };
    setup() {
        this.state = useState({ left: this.props.start, right: null, zoom: 1 });
        const panel = useRef("panel");
        const onKey = (ev) => {
            if (ev.key === "Escape") this.props.onClose();
            if (ev.key === "ArrowRight") this.move(1);
            if (ev.key === "ArrowLeft") this.move(-1);
            if (ev.key === "+" || ev.key === "=") this.zoom(1);
            if (ev.key === "-") this.zoom(-1);
        };
        const previous = document.activeElement;
        onMounted(() => {
            panel.el.focus();
            document.addEventListener("keydown", onKey);
        });
        onWillUnmount(() => {
            document.removeEventListener("keydown", onKey);
            previous?.focus?.();
        });
    }
    get shown() {
        return this.state.right === null ? [this.state.left] : [this.state.left, this.state.right];
    }
    move(step) {
        const count = this.props.photos.length;
        const side = this.state.right === null ? "left" : "right";
        this.state[side] = (this.state[side] + step + count) % count;
    }
    zoom(step) {
        this.state.zoom = Math.min(5, Math.max(1, this.state.zoom + step * 0.5));
    }
    wheel(ev) {
        if (!ev.ctrlKey) return; // plain scrolling moves around the photo
        ev.preventDefault();
        this.zoom(ev.deltaY < 0 ? 1 : -1);
    }
    compare() {
        this.state.right = this.state.right === null ? (this.state.left + 1) % this.props.photos.length : null;
    }
}

/** One case: the customer and history, the conversation, and the tools. */
class ProCase extends Component {
    static template = "kach_vet.ProCase";
    static components = { ...PARTS, Sla, Viewer };
    static props = { id: Number, inline: { type: Boolean, optional: true }, onChanged: { type: Function, optional: true }, onGone: { type: Function, optional: true } };
    setup() {
        this.when = when;
        this.calls = useState(calls);
        this.accept = ACCEPT;
        this.join = (parts) => parts.filter(Boolean).join(" · ");
        this.urgencyIcon = URGENCY_ICON;
        this.tabs = [{ id: "talk", label: "Conversation" }, { id: "customer", label: "Customer" }, { id: "tools", label: "Tools" }];
        this.end = useRef("end");
        this.box = useRef("box");
        this.state = useState({
            loading: true, error: null, c: null, options: null, tab: "talk", busy: false, sending: false,
            text: drafts.get(this.props.id) || "", internal: false, files: [], uploads: [], product: null, picked: 0, canned: true,
            viewer: null, sheet: null, form: {}, errors: {}, allEvents: false,
            search: "", results: null, rx: this.blankRx(), ticks: {}, disease: null,
        });
        this.count = 0;
        this.load();
        this.loadOptions();
        usePolling(() => this.load(true));
        onMounted(() => this.reveal());
        onPatched(() => this.reveal());
        onWillUnmount(() => {
            clearTimeout(this.timer);
            if (this.state.text.trim()) drafts.set(this.props.id, this.state.text);
            else drafts.delete(this.props.id);
        });
    }
    blankRx() {
        return { product: null, dose: "", duration: "", instructions: "", remind: false, days: "" };
    }
    get path() {
        return "/pro/cases/" + this.props.id;
    }
    async load(poll = false) {
        try {
            this.show(await api.get(this.path + (poll ? "?poll=1" : "")));
        } catch (error) {
            if (error.status === 404 && this.state.c) {
                toasts.show("This case has moved to someone else.");
                this.leave();
            } else if (!this.state.c) this.state.error = error; // a failed poll keeps what is on screen
        }
        this.state.loading = false;
    }
    async loadOptions() {
        try {
            this.state.options = await api.get("/pro/options");
        } catch {
            this.state.options = null; // the sheets that need it ask again
        }
    }
    show(c) {
        this.state.c = c;
        this.state.error = null;
        if (this.state.disease === null && c.diseases.length) this.state.disease = c.diseases[0].id;
    }
    leave() {
        if (this.props.onGone) this.props.onGone();
        else router.go("/pro", { replace: true });
    }
    /** Keep the newest message in view, only when there is a new one. The thread scrolls, not the page. */
    reveal() {
        const list = this.end.el;
        const count = this.state.c?.messages.length || 0;
        if (list && count > this.count) {
            list.scrollTo({ top: list.scrollHeight, behavior: this.count && !reducedMotion() ? "smooth" : "auto" });
            this.count = count;
        }
        if (!list) this.count = 0;
    }
    go(path) {
        router.go(path);
    }
    // ------------------------------------------------------------------ photos
    get photos() {
        const c = this.state.c;
        return [...c.files, ...c.messages.flatMap((m) => m.files), ...(c.history?.events || []).flatMap((e) => e.files)]
            .filter((f) => f.mimetype.startsWith("image/"));
    }
    view(file) {
        this.state.viewer = this.photos.findIndex((f) => f.id === file.id);
    }
    // ------------------------------------------------------------------ history
    get events() {
        const all = this.state.c.history.events;
        return this.state.allEvents ? all : all.slice(0, 6);
    }
    get deaths() {
        const days = [...this.state.c.history.days].reverse();
        const top = Math.max(1, ...days.map((d) => d.mortality));
        const width = 320 / Math.max(days.length, 7);
        return days.map((d, i) => ({ id: d.id, x: i * width + 2, w: width - 4, h: Math.max(2, (d.mortality / top) * 60), label: `${this.day(d.date)}: ${d.mortality} died` }));
    }
    day(iso) {
        return new Date(iso.slice(0, 10) + "T12:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
    }
    // ------------------------------------------------------------------ writing
    get matches() {
        const typed = this.state.text.match(/^\/([\w-]*)$/);
        if (!typed || !this.state.canned || !this.state.options) return [];
        return this.state.options.canned.filter((r) => r.shortcut.includes(typed[1].toLowerCase())).slice(0, 6);
    }
    type(ev) {
        this.state.text = ev.target.value;
        this.state.canned = true;
        this.state.picked = 0;
    }
    use(reply) {
        this.state.text = reply.body;
        this.box.el.focus();
    }
    keydown(ev) {
        const matches = this.matches;
        if (matches.length) {
            const step = { ArrowDown: 1, ArrowUp: -1 }[ev.key];
            if (step) {
                ev.preventDefault();
                this.state.picked = (this.state.picked + step + matches.length) % matches.length;
            } else if (ev.key === "Enter" || ev.key === "Tab") {
                ev.preventDefault();
                this.use(matches[this.state.picked]);
            } else if (ev.key === "Escape") this.state.canned = false;
        } else if (ev.key === "Enter" && (ev.ctrlKey || ev.metaKey)) this.send();
    }
    async attach(ev) {
        const chosen = [...ev.target.files];
        ev.target.value = "";
        for (const file of chosen) {
            this.state.uploads.push({ key: uuid(), name: file.name, progress: 0 });
            const live = this.state.uploads[this.state.uploads.length - 1];
            try {
                this.state.files.push(await api.upload(this.path + "/files", file, (part) => (live.progress = part)));
            } catch (error) {
                toasts.show(`${file.name}: ${error.fields.file || error.message}`, { type: "error" });
            }
            this.state.uploads = this.state.uploads.filter((u) => u.key !== live.key);
        }
    }
    get canSend() {
        return !this.state.sending && !this.state.uploads.length && !!(this.state.text.trim() || this.state.files.length || this.state.product);
    }
    async send(wait = false) {
        if (!this.canSend) return;
        if (wait && !this.state.text.trim()) return toasts.show("Write what you need from the customer first.");
        this.state.sending = true;
        this.uuid ||= uuid(); // kept until it is sent, so a retry cannot post twice
        try {
            this.show(await api.post(this.path + "/messages", {
                body: this.state.text.trim(), internal: this.state.internal && !wait, wait, client_uuid: this.uuid,
                attachment_ids: this.state.files.map((f) => f.id), product_id: this.state.product?.id,
            }));
            this.uuid = null;
            Object.assign(this.state, { text: "", files: [], product: null });
            this.props.onChanged?.();
        } catch (error) {
            toasts.show(error.message, { type: "error" });
        }
        this.state.sending = false;
    }
    // ------------------------------------------------------------------ products and recommendations
    look(value) {
        this.state.search = value;
        clearTimeout(this.timer);
        if (value.trim().length < 2) return (this.state.results = null);
        this.timer = setTimeout(async () => {
            try {
                const found = await api.get("/products?limit=6&q=" + encodeURIComponent(value.trim()));
                if (value === this.state.search) this.state.results = found.items;
            } catch (error) {
                toasts.show(error.message, { type: "error" });
            }
        }, 300);
    }
    insert(product) {
        this.state.product = product;
        this.state.internal = false;
        this.state.tab = "talk";
        toasts.show("Product card added to your reply.");
    }
    recommend(product) {
        this.state.rx.product = product;
        this.state.errors = {};
    }
    async sendRx() {
        const { product, dose, duration, instructions, remind, days } = this.state.rx;
        if (remind && !(Number.isInteger(Number(days)) && Number(days) > 0)) {
            return (this.state.errors = { remind_days: "Enter the number of days." });
        }
        const done = await this.act("recommendation", {
            product_id: product?.id, dose, duration, instructions, remind_days: remind ? Number(days) : 0 }, "Recommendation sent.");
        if (done) this.state.rx = this.blankRx();
    }
    // ------------------------------------------------------------------ actions
    async act(action, body = {}, message = null) {
        if (this.state.busy) return false;
        this.state.busy = true;
        this.state.errors = {};
        let result = null;
        try {
            result = await api.post(`${this.path}/${action}`, body);
            if (result.messages) this.show(result);
            this.state.sheet = null;
            if (message) toasts.show(message, { type: "success" });
            this.props.onChanged?.();
        } catch (error) {
            this.state.errors = error.fields;
            if (!Object.keys(error.fields).length) toasts.show(error.message, { type: "error" });
            if (error.status === 409 || error.status === 404) await this.load(true);
        }
        this.state.busy = false;
        return result;
    }
    open(sheet, form = {}) {
        if (!this.state.options) this.loadOptions();
        Object.assign(this.state, { sheet, form, errors: {} });
    }
    async assign() {
        const { employee_id, reason } = this.state.form;
        const result = await this.act("assign", { employee_id, reason }, "Case handed on.");
        if (!result) return;
        if (result.visible) this.load(true);
        else this.leave();
    }
    async call() {
        const result = await this.act("call");
        if (result) {
            this.open("phone", { phone: result.phone });
            window.location.href = "tel:" + result.phone.replace(/[^\d+]/g, "");
            this.load(true);
        }
    }
    get diseaseChecks() {
        return this.state.c.diseases.find((d) => d.id === this.state.disease)?.checks || [];
    }
    flag() {
        const checks = this.diseaseChecks.filter((c) => this.state.ticks[c]);
        this.act("flag", { disease_id: this.state.disease, checks }, "The technical managers have been told.");
    }
}

class ProHome extends Component {
    static template = "kach_vet.ProHome";
    static components = { ...PARTS, Sla, Figure, ProCase };
    static props = ["*"];
    setup() {
        this.when = when;
        this.urgencyIcon = URGENCY_ICON;
        this.calls = useState(calls);
        this.router = useState(router);
        this.wide = useWide("(min-width: 1024px)");
        this.state = useState({ loading: true, error: null, items: [], summary: null, confirm: null, shown: null });
        useReorder("rows");
        this.load();
        usePolling(() => this.load());
    }
    get queue() {
        return this.router.current.query.queue || "new";
    }
    get selected() {
        return this.wide.on ? Number(this.router.current.query.case) || null : null;
    }
    get queues() {
        return QUEUES.filter((q) => !q.manager || this.state.summary?.is_manager);
    }
    get current() {
        return QUEUES.find((q) => q.id === this.queue) || QUEUES[0];
    }
    get figures() {
        const k = this.state.summary.kpis;
        const minutes = k.first_reply_minutes;
        return [
            { label: "Open cases", value: k.open }, { label: "Unassigned", value: k.unassigned },
            { label: "Breaching SLA", value: k.breaching, danger: k.breaching > 0 }, { label: "My active", value: k.mine },
            { label: "Average first response today", value: minutes === null ? "–" : span(minutes * 60000) },
            { label: "My rating (30 days)", value: k.rating === null ? "–" : k.rating.toFixed(1), hint: k.rated ? `${k.rated} rated` : "No ratings yet" },
        ];
    }
    waited(row) {
        return row.submitted_on ? span(new Date() - new Date(row.submitted_on)) : "";
    }
    async load() {
        const queue = this.queue;
        try {
            const [summary, list] = await Promise.all([api.get("/pro/summary"), api.get("/pro/queue?queue=" + queue)]);
            if (queue !== this.queue) return;
            Object.assign(this.state, { summary, items: list.items, error: null, shown: queue });
        } catch (error) {
            if (this.state.shown !== queue) this.state.error = error;
        }
        this.state.loading = false;
    }
    pick(queue) {
        router.go("/pro?queue=" + queue);
        Object.assign(this.state, { loading: true, items: [], error: null });
        this.load();
    }
    open(id) {
        router.go(this.wide.on ? `/pro?queue=${this.queue}&case=${id}` : "/pro/cases/" + id);
    }
    close() {
        router.go("/pro?queue=" + this.queue);
        this.load();
    }
    async claim(row) {
        try {
            await api.post(`/pro/cases/${row.id}/claim`);
            toasts.show("The case is yours.", { type: "success" });
            this.open(row.id);
        } catch (error) {
            toasts.show(error.message, { type: "error" });
        }
        this.load();
    }
    async appointment(row, action) {
        this.state.confirm = null;
        try {
            await api.post(`/pro/appointments/${row.id}/${action}`);
        } catch (error) {
            toasts.show(error.message, { type: "error" });
        }
        this.load();
    }
    cancel(row) {
        this.state.confirm = { message: `Cancel ${row.customer}'s appointment? They will be told.`, yes: () => this.appointment(row, "cancel") };
    }
}

class ProCasePage extends Component {
    static template = "kach_vet.ProCasePage";
    static components = { ProCase };
    static props = ["*"];
    get id() {
        return Number(router.current.params.id);
    }
}

/** The server refuses everyone else too; this only avoids showing them a broken page. */
const forPros = (component) =>
    class extends Component {
        static template = "kach_vet.ProGate";
        static components = { EmptyState, Inner: component };
        static props = ["*"];
        setup() {
            this.session = useState(session);
        }
    };

registerRoute("/pro", { component: forPros(ProHome), tab: "pro", title: "Vet dashboard" });
registerRoute("/pro/cases/:id", { component: forPros(ProCasePage), tab: "pro", title: "Case", back: "/pro" });
