/** @odoo-module **/
// Ask a Vet (plan S21-S23): home, the four-step new request, and the case conversation.
import { Component, onMounted, onPatched, onWillUnmount, useRef, useState } from "@odoo/owl";
import { KachVetIcon } from "../../../shared/kach_vet_icons";
import { Button, EmptyState, ErrorState, Segmented, Sheet, Skeleton, TextField } from "../../components/components";
import { api } from "../../core/api";
import { reducedMotion } from "../../core/motion";
import { router, registerRoute } from "../../core/router";
import { calls } from "../../core/calls";
import { session, toasts } from "../../core/state";
import { Confirm, RecordSheet, uuid } from "../animals/animals";
import { AskAssistant } from "../assistant/ask_assistant";

const PARTS = { KachVetIcon, Button, EmptyState, ErrorState, Segmented, Sheet, Skeleton, TextField, Confirm };
const POLL_MS = 15000;
const STEPS = ["Who is it about?", "What is happening?", "Photos and files", "Check and send"];
const OPEN_STATES = ["submitted", "triaged", "assigned", "in_progress", "awaiting"];
const ACCEPT = "image/jpeg,image/png,video/mp4,video/quicktime,video/webm,application/pdf";
const RECORD_TYPE = { vaccine: "vaccination", antiparasitic: "deworming" };

export const casePath = (card) => (card.state === "draft" ? "/vet/new?id=" + card.id : "/vet/cases/" + card.id);

/** "14:05" today, "3 Jan, 14:05" otherwise. The server sends UTC. */
export function when(iso) {
    if (!iso) return "";
    const date = new Date(iso);
    const time = date.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
    return date.toDateString() === new Date().toDateString() ? time
        : `${date.toLocaleDateString("en-GB", { day: "numeric", month: "short" })}, ${time}`;
}

const fileIcon = (mimetype) => (mimetype.startsWith("video/") ? "play" : "file");

/** The call and WhatsApp buttons; nothing is shown until KPRL sets the numbers. */
export class VetLine extends Component {
    static template = "kach_vet.VetLine";
    static components = { KachVetIcon };
    static props = {};
    setup() {
        this.session = useState(session);
    }
    get whatsapp() {
        const number = this.session.config.support_whatsapp;
        return number ? "https://wa.me/" + number.replace(/\D/g, "") : null;
    }
}

class VetHome extends Component {
    static template = "kach_vet.VetHome";
    static components = { ...PARTS, VetLine, AskAssistant };
    static props = ["*"];
    setup() {
        this.when = when;
        this.session = useState(session);
        this.tabs = [{ id: "open", label: "Open" }, { id: "closed", label: "Closed" }];
        this.state = useState({ tab: "open", items: [], cursor: null, loading: true, error: null, options: null });
        if (!session.config.species.length) session.loadConfig();
        api.get("/consultations/options").then((options) => (this.state.options = options)).catch(() => {});
        this.load();
    }
    async load(more = false) {
        const tab = this.state.tab;
        const query = new URLSearchParams({ tab });
        if (more) query.set("cursor", this.state.cursor);
        else this.state.loading = true;
        this.state.error = null;
        try {
            const data = await api.get("/consultations?" + query);
            if (tab !== this.state.tab) return;
            this.state.items = more ? [...this.state.items, ...data.items] : data.items;
            this.state.cursor = data.next_cursor;
        } catch (error) {
            this.state.error = error;
        }
        this.state.loading = false;
    }
    dashboard() {
        router.go("/pro");
    }
    appointments() {
        router.go("/appointments");
    }
    pick(tab) {
        this.state.tab = tab;
        this.load();
    }
    start() {
        router.go("/vet/new");
    }
    open(card) {
        router.go(casePath(card));
    }
    get opensAt() {
        return when(this.state.options?.opens_at);
    }
}

class NewCase extends Component {
    static template = "kach_vet.NewCase";
    static components = { ...PARTS, VetLine };
    static props = ["*"];
    setup() {
        this.steps = STEPS;
        this.accept = ACCEPT;
        this.fileIcon = fileIcon;
        this.when = when;
        this.session = useState(session);
        const query = router.current.query;
        this.id = Number(query.id) || null;
        this.source = { product_id: Number(query.product) || undefined, article_id: Number(query.article) || undefined };
        this.state = useState({
            step: 0, back: false, loading: true, loadError: null, busy: false, errors: {}, problem: "", saved: "",
            options: null, symptoms: [], files: [], uploads: [], sent: null, share: true, confirm: null,
            form: { subject_kind: query.animal ? "animal" : query.unit ? "unit" : query.farm ? "farm" : null,
                    subject_id: Number(query.animal || query.unit || query.farm) || null,
                    category: null, subject: String(query.subject || "").slice(0, 80), description: "", onset: null, affected_count: "", dead_count: "",
                    urgency_user: "routine", symptom_ids: [] },
        });
        this.dirty = false;
        this.load();
        onWillUnmount(() => {
            clearTimeout(this.timer);
            if (!this.state.sent && this.dirty) this.save().catch(() => {});
        });
    }
    async load() {
        Object.assign(this.state, { loading: true, loadError: null });
        try {
            this.state.options = await api.get("/consultations/options");
            if (this.id) await this.resume();
            else if (this.source.product_id) this.state.form.category = "product";
            if (this.state.form.subject_kind) await this.loadSymptoms();
        } catch (error) {
            this.state.loadError = error;
        }
        this.state.loading = false;
    }
    async resume() {
        const data = await api.get("/consultations/" + this.id);
        if (data.state !== "draft") return router.go("/vet/cases/" + this.id, { replace: true });
        const form = this.state.form;
        Object.assign(form, {
            subject_kind: data.about ? data.about.kind : "none", subject_id: data.about ? data.about.id : null,
            category: data.category, subject: data.subject || "", description: data.description || "", onset: data.onset,
            affected_count: String(data.affected_count || ""), dead_count: String(data.dead_count || ""),
            urgency_user: data.urgency, symptom_ids: data.symptom_ids,
        });
        this.state.files = data.files;
        // from the assistant: the text is there, who it is about is not
        this.state.step = data.from_assistant && !data.about ? 0 : 1;
    }
    get subject() {
        const form = this.state.form;
        return this.state.options.subjects.find((s) => s.kind === form.subject_kind && s.id === form.subject_id);
    }
    get isGroup() {
        return ["unit", "farm"].includes(this.state.form.subject_kind);
    }
    get urgent() {
        return this.state.form.urgency_user === "urgent"
            || this.state.symptoms.some((s) => s.emergency && this.state.form.symptom_ids.includes(s.id));
    }
    get categoryLabel() {
        return this.state.options.categories.find((c) => c.id === this.state.form.category)?.label;
    }
    async loadSymptoms() {
        const species = this.subject?.species_id;
        this.state.symptoms = species ? await api.get(`/species/${species}/symptoms`).catch(() => []) : [];
    }
    async choose(kind, id) {
        const form = this.state.form;
        if (form.subject_kind !== kind || form.subject_id !== id) form.symptom_ids = [];
        form.subject_kind = kind;
        form.subject_id = id;
        this.dirty = true;
        await this.loadSymptoms();
        this.next();
    }
    set(key, value) {
        this.state.form[key] = value;
        delete this.state.errors[key];
        this.dirty = true;
        this.state.saved = "";
        clearTimeout(this.timer);
        // only once a draft exists: the first save happens on moving to the next step
        if (this.id) this.timer = setTimeout(() => this.save().catch(() => {}), 800);
    }
    toggleSymptom(id) {
        const chosen = this.state.form.symptom_ids;
        this.set("symptom_ids", chosen.includes(id) ? chosen.filter((c) => c !== id) : [...chosen, id]);
    }
    /** Saves are queued so that two can never create two drafts. */
    save() {
        const run = async () => {
            const form = this.state.form;
            const body = { ...form, affected_count: Number(form.affected_count) || 0, dead_count: Number(form.dead_count) || 0 };
            if (!body.subject_kind) delete body.subject_kind;
            this.dirty = false;
            try {
                if (this.id) {
                    await api.patch("/consultations/" + this.id, body);
                } else {
                    this.id = (await api.post("/consultations", { ...body, ...this.source })).id;
                    window.history.replaceState(window.history.state, "", "/app/vet/new?id=" + this.id);
                }
                this.state.saved = "Draft saved";
            } catch (error) {
                this.dirty = true;
                throw error;
            }
        };
        this.queue = (this.queue || Promise.resolve()).catch(() => {}).then(run);
        return this.queue;
    }
    show(step) {
        this.state.back = step < this.state.step;
        this.state.step = step;
        this.state.problem = "";
        window.scrollTo(0, 0);
    }
    check() {
        const form = this.state.form;
        const errors = {};
        if (!form.category) errors.category = "Choose what this is about.";
        if (form.subject.trim().length < 3) errors.subject = "Give it a short title.";
        if (form.description.trim().length < 10) errors.description = "Describe what is happening.";
        this.state.errors = errors;
        return !Object.keys(errors).length;
    }
    async next() {
        if (this.state.step === 1 && !this.check()) return;
        clearTimeout(this.timer);
        this.state.busy = true;
        this.state.problem = "";
        try {
            await this.save();
            this.show(this.state.step + 1);
        } catch (error) {
            this.state.errors = error.fields || {};
            this.state.problem = error.message;
        }
        this.state.busy = false;
    }
    async attach(ev) {
        const chosen = [...ev.target.files];
        ev.target.value = "";
        for (const file of chosen) {
            const item = { key: uuid(), name: file.name, progress: 0 };
            this.state.uploads.push(item);
            const live = this.state.uploads[this.state.uploads.length - 1];
            try {
                const saved = await api.upload(`/consultations/${this.id}/files`, file, (part) => (live.progress = part));
                this.state.files.push(saved);
            } catch (error) {
                toasts.show(`${file.name}: ${error.fields.file || error.message}`, { type: "error" });
            }
            this.state.uploads = this.state.uploads.filter((u) => u.key !== item.key);
        }
    }
    async removeFile(file) {
        try {
            await api.delete(`/consultations/${this.id}/files/${file.id}`);
            this.state.files = this.state.files.filter((f) => f.id !== file.id);
        } catch (error) {
            toasts.show(error.message, { type: "error" });
        }
    }
    async send() {
        this.state.busy = true;
        this.state.problem = "";
        clearTimeout(this.timer);
        try {
            await this.save();
            this.state.sent = await api.post(`/consultations/${this.id}/submit`, {
                consent_history: this.state.share && this.state.form.subject_kind !== "none" });
            window.scrollTo(0, 0);
        } catch (error) {
            this.state.problem = Object.values(error.fields || {})[0] || error.message;
        }
        this.state.busy = false;
    }
    discard() {
        this.state.confirm = {
            message: "Delete this draft and its files?",
            yes: async () => {
                this.state.confirm = null;
                clearTimeout(this.timer);
                try {
                    if (this.id) await api.delete("/consultations/" + this.id);
                    this.dirty = false;
                    router.back("/vet");
                } catch (error) {
                    toasts.show(error.message, { type: "error" });
                }
            },
        };
    }
    view() {
        router.go("/vet/cases/" + this.state.sent.id, { replace: true });
    }
}

class CaseThread extends Component {
    static template = "kach_vet.CaseThread";
    static components = { ...PARTS, VetLine, RecordSheet };
    static props = ["*"];
    setup() {
        this.id = Number(router.current.params.id);
        this.calls = useState(calls);
        this.when = when;
        this.accept = ACCEPT;
        this.fileIcon = fileIcon;
        this.end = useRef("end");
        this.state = useState({
            loading: true, loadError: null, data: null, text: "", files: [], uploads: [], outbox: [], details: false,
            record: null, confirm: null, busy: false, stars: 0, comment: "",
        });
        this.count = 0;
        this.load();
        this.retryQueued = () => this.state.outbox.filter((m) => m.status === "queued").forEach((m) => this.deliver(m));
        onMounted(() => {
            window.addEventListener("online", this.retryQueued);
            this.timer = setInterval(() => {
                if (document.visibilityState === "visible" && this.open) this.load();
            }, POLL_MS);
            this.reveal();
        });
        onPatched(() => this.reveal());
        onWillUnmount(() => {
            window.removeEventListener("online", this.retryQueued);
            clearInterval(this.timer);
        });
    }
    async load() {
        try {
            const data = await api.get("/consultations/" + this.id);
            if (data.state === "draft") return router.go("/vet/new?id=" + this.id, { replace: true });
            this.state.data = data;
            this.state.loadError = null;
        } catch (error) {
            // a failed poll keeps what is on screen
            if (!this.state.data) this.state.loadError = error;
        }
        this.state.loading = false;
    }
    /** Keep the newest message in view, but only when there is a new one. */
    reveal() {
        const count = (this.state.data?.messages.length || 0) + this.state.outbox.length;
        if (count > this.count && this.end.el) {
            this.end.el.scrollIntoView({ block: "nearest", behavior: this.count && !reducedMotion() ? "smooth" : "auto" });
        }
        this.count = count;
    }
    get open() {
        return OPEN_STATES.includes(this.state.data?.state);
    }
    get canRecord() {
        return ["animal", "unit"].includes(this.state.data.about?.kind);
    }
    get remindPath() {
        const about = this.state.data.about;
        return `/reminders/new?${about.kind}=${about.id}`;
    }
    go(path) {
        router.go(path);
    }
    record(item) {
        const about = this.state.data.about;
        this.state.record = {
            animal: { id: about.id, species_id: about.species_id, name: about.name },
            path: about.kind === "unit" ? "/units/" + about.id : undefined,
            hide: about.kind === "unit" ? ["death"] : [],
            preset: { type: RECORD_TYPE[item.category] || "medication", product_id: item.product_id || 0 },
        };
    }
    async attach(ev) {
        const chosen = [...ev.target.files];
        ev.target.value = "";
        for (const file of chosen) {
            this.state.uploads.push({ key: uuid(), name: file.name, progress: 0 });
            const live = this.state.uploads[this.state.uploads.length - 1];
            try {
                this.state.files.push(await api.upload(`/consultations/${this.id}/files`, file, (part) => (live.progress = part)));
            } catch (error) {
                toasts.show(`${file.name}: ${error.fields.file || error.message}`, { type: "error" });
            }
            this.state.uploads = this.state.uploads.filter((u) => u.key !== live.key);
        }
    }
    submit(ev) {
        ev.preventDefault();
        const body = this.state.text.trim();
        if ((!body && !this.state.files.length) || this.state.uploads.length) return;
        this.state.outbox.push({ client_uuid: uuid(), body, files: this.state.files, status: "sending" });
        this.state.text = "";
        this.state.files = [];
        this.deliver(this.state.outbox[this.state.outbox.length - 1]);
    }
    /** The same client_uuid on every try, so a message can't be posted twice. */
    async deliver(message) {
        message.status = "sending";
        try {
            const sent = await api.post(`/consultations/${this.id}/messages`, {
                body: message.body, client_uuid: message.client_uuid, attachment_ids: message.files.map((f) => f.id) });
            await this.load();
            this.state.outbox = this.state.outbox.filter((m) => m.client_uuid !== sent.client_uuid);
        } catch (error) {
            message.status = error.status === 0 ? "queued" : "failed";
            if (error.status !== 0) toasts.show(error.message, { type: "error" });
        }
    }
    async act(action, body = {}) {
        this.state.busy = true;
        try {
            this.state.data = await api.post(`/consultations/${this.id}/${action}`, body);
        } catch (error) {
            toasts.show(error.message, { type: "error" });
            await this.load();
        }
        this.state.busy = false;
    }
    cancel() {
        this.state.confirm = {
            message: "Cancel this request? A vet will no longer reply to it.",
            yes: () => {
                this.state.confirm = null;
                this.act("cancel");
            },
        };
    }
}

registerRoute("/vet", { component: VetHome, tab: "vet", title: "Ask a Vet" });
registerRoute("/vet/new", { component: NewCase, tab: "vet", title: "New request", back: "/vet" });
registerRoute("/vet/cases/:id", { component: CaseThread, tab: "vet", title: "Request", back: "/vet" });
