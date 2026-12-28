/** @odoo-module **/
// My Animals (plan S6-S9): list, add/edit, profile with history and weight, add record.
import { Component, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { KachVetIcon } from "../../../shared/kach_vet_icons";
import { Button, EmptyState, ErrorState, Segmented, Sheet, Skeleton, TextField } from "../../components/components";
import { api } from "../../core/api";
import { router, registerRoute } from "../../core/router";
import { session, toasts } from "../../core/state";
import { CareSwitch } from "../farms/care_switch";

const PARTS = { KachVetIcon, Button, EmptyState, ErrorState, Segmented, Sheet, Skeleton, TextField };
export const day = (iso) => (iso ? new Date(iso + "T00:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : "");
export const today = () => new Date().toLocaleDateString("en-CA"); // YYYY-MM-DD in local time
export const uuid = () => (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`);

/** Run a save; if the server asks "are you sure?", show its question and repeat with confirm. */
export async function guarded(state, send) {
    state.busy = true;
    state.errors = {};
    state.problem = "";
    try {
        await send(false);
    } catch (error) {
        if (error.code === "confirm_required") {
            state.confirm = { message: error.message, yes: () => { state.confirm = null; guarded(state, () => send(true)); } };
        } else {
            state.errors = error.fields || {};
            state.problem = Object.keys(state.errors).length ? "" : error.message;
        }
    } finally {
        state.busy = false;
    }
}

/** Shrink a photo in the browser before sending it. */
export async function toJpeg(file) {
    const bitmap = await createImageBitmap(file);
    for (let edge = 1600; edge >= 400; edge -= 300) {
        const scale = Math.min(1, edge / Math.max(bitmap.width, bitmap.height));
        const canvas = document.createElement("canvas");
        canvas.width = Math.round(bitmap.width * scale);
        canvas.height = Math.round(bitmap.height * scale);
        canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
        const data = canvas.toDataURL("image/jpeg", 0.8).split(",")[1];
        if (data.length * 0.75 < 650 * 1024) return data;
    }
    throw new Error("too large");
}

/** Send one file; a failure is reported but does not lose what was already saved. */
export async function upload(path, file) {
    const form = new FormData();
    form.append("file", file, file.name);
    try {
        await api.post(path, form);
        return true;
    } catch (error) {
        toasts.show(`${file.name}: ${error.fields.file || error.message}`, { type: "error" });
        return false;
    }
}

export class Confirm extends Component {
    static template = "kach_vet.Confirm";
    static components = PARTS;
    static props = { message: String, yes: Function, no: Function, yesLabel: { type: String, optional: true }, noLabel: { type: String, optional: true } };
    static defaultProps = { yesLabel: "Save anyway", noLabel: "Cancel" };
}

class AnimalList extends Component {
    static template = "kach_vet.AnimalList";
    static components = { ...PARTS, CareSwitch };
    static props = ["*"];
    setup() {
        this.filters = [{ id: "active", label: "Active" }, { id: "archived", label: "Archived" }];
        this.session = useState(session);
        this.state = useState({ status: "active", q: "", species: 0, due: false, items: [], cursor: null, loading: true, error: null });
        this.day = day;
        onWillUnmount(() => clearTimeout(this.timer));
        if (!session.config.species.length) session.loadConfig();
        this.load();
    }
    async load(more = false) {
        const ticket = (this.ticket = (this.ticket || 0) + 1);
        const query = new URLSearchParams({ status: this.state.status, q: this.state.q });
        if (this.state.species) query.set("species_id", this.state.species);
        if (this.state.due) query.set("due", "soon");
        if (more) query.set("cursor", this.state.cursor);
        else this.state.loading = true;
        this.state.error = null;
        try {
            const data = await api.get("/animals?" + query);
            if (ticket !== this.ticket) return; // a newer search has been sent
            this.state.items = more ? this.state.items.concat(data.items) : data.items;
            this.state.cursor = data.next_cursor;
        } catch (error) {
            if (ticket === this.ticket) this.state.error = error;
        }
        if (ticket === this.ticket) this.state.loading = false;
    }
    search(value) {
        this.state.q = value;
        clearTimeout(this.timer);
        this.timer = setTimeout(() => this.load(), 300);
    }
    filter(status) {
        this.state.status = status;
        this.load();
    }
    open(path) {
        router.go(path);
    }
    pickSpecies(id) {
        this.state.species = this.state.species === id ? 0 : id;
        this.load();
    }
    dueSoon() {
        this.state.due = !this.state.due;
        this.load();
    }
    caption(animal) {
        return [animal.species_name, animal.breed_name, animal.age_label].filter(Boolean).join(" · ");
    }
}

class AnimalForm extends Component {
    static template = "kach_vet.AnimalForm";
    static components = { ...PARTS, Confirm };
    static props = ["*"];
    setup() {
        this.session = useState(session);
        this.id = Number(router.current.params.id) || null;
        this.today = today();
        this.clientUuid = uuid();
        this.sexes = [{ id: "male", label: "Male" }, { id: "female", label: "Female" }, { id: "unknown", label: "Unknown" }];
        this.state = useState({
            loading: Boolean(this.id), loadError: null, busy: false, errors: {}, problem: "", confirm: null,
            breeds: [], estimate: false, photo: null, photoUrl: null, allergies: [], leave: null,
            form: { name: "", species_id: 0, breed_id: 0, sex: "unknown", neutered: false, birth_date: "", age: "", unit: "months",
                    weight: "", tag_no: "", colour_markings: "", notes: "" },
        });
        this.original = "";
        router.blocker = (proceed) => {
            if (this.done || this.snapshot() === this.original) return false;
            this.state.leave = () => { this.done = true; this.state.leave = null; proceed(); };
            return true;
        };
        onWillUnmount(() => (router.blocker = null));
        onWillStart(async () => {
            if (!session.config.species.length) await session.loadConfig();
        });
        if (this.id) this.load();
        else this.original = this.snapshot();
    }
    snapshot() {
        return JSON.stringify([this.state.form, this.state.allergies, Boolean(this.state.photo)]);
    }
    addAllergy() {
        this.state.allergies.push({ substance: "", severity: "", reaction: "" });
    }
    async load() {
        this.state.loadError = null;
        try {
            const a = await api.get(`/animals/${this.id}`);
            const form = this.state.form;
            for (const key of ["name", "sex", "neutered", "birth_date", "tag_no", "colour_markings", "notes"]) {
                form[key] = a[key] || (key === "neutered" ? false : "");
            }
            form.species_id = a.species_id;
            form.breed_id = a.breed_id || 0;
            form.age = a.age_estimate_months ? String(a.age_estimate_months) : "";
            this.state.estimate = Boolean(a.age_estimate_months);
            this.state.photoUrl = a.photo_url;
            this.state.allergies = a.allergy_list.map((x) => ({ substance: x.substance, severity: x.severity || "", reaction: x.reaction || "" }));
            await this.loadBreeds();
            this.original = this.snapshot();
            this.state.loading = false;
        } catch (error) {
            this.state.loadError = error;
        }
    }
    async loadBreeds() {
        const id = this.state.form.species_id;
        this.state.breeds = id ? await api.get(`/species/${id}/breeds`).catch(() => []) : [];
    }
    species(id) {
        if (this.state.form.species_id === id) return;
        this.state.form.species_id = id;
        this.state.form.breed_id = 0;
        this.loadBreeds();
    }
    get canNeuter() {
        const found = this.session.config.species.find((s) => s.id === this.state.form.species_id);
        return Boolean(found) && ["dog", "cat", "rabbit"].includes(found.code);
    }
    async pick(ev) {
        const file = ev.target.files[0];
        if (!file) return;
        try {
            this.state.photo = await toJpeg(file);
            this.state.photoUrl = "data:image/jpeg;base64," + this.state.photo;
        } catch {
            toasts.show("That photo could not be read. Try another one.", { type: "error" });
        }
    }
    save(ev) {
        ev.preventDefault();
        const f = this.state.form;
        const factor = { weeks: 0.23, months: 1, years: 12 }[f.unit];
        const body = {
            name: f.name, species_id: f.species_id || null, breed_id: f.breed_id || null, sex: f.sex,
            neutered: this.canNeuter && f.neutered, tag_no: f.tag_no, colour_markings: f.colour_markings,
            allergy_list: this.state.allergies, notes: f.notes,
            birth_date: this.state.estimate ? null : f.birth_date || null,
            age_estimate_months: this.state.estimate && f.age ? Math.max(1, Math.round(f.age * factor)) : null,
        };
        if (!this.id) Object.assign(body, { weight: f.weight || null, client_uuid: this.clientUuid });
        guarded(this.state, async (confirm) => {
            const saved = this.id
                ? await api.patch(`/animals/${this.id}`, body)
                : await api.post("/animals", { ...body, confirm }, uuid());
            if (saved.queued) {
                toasts.show(this.state.photo ? "Saved on this phone. Add the photo once it has synced." : "Saved on this phone. It will sync when you reconnect.", { type: "success" });
                this.done = true;
                return router.go(this.id ? `/animals/${this.id}` : "/animals", { replace: true });
            }
            if (this.state.photo) {
                await api.post(`/animals/${saved.id}/photo`, { image: this.state.photo })
                    .catch(() => toasts.show("Saved, but the photo did not upload. Add it again from Edit.", { type: "error" }));
            }
            toasts.show(`${saved.name} saved`, { type: "success" });
            this.done = true;
            router.go(`/animals/${saved.id}`, { replace: true });
        });
    }
}

const TILES = [
    { id: "vaccination", label: "Vaccination", icon: "shield" },
    { id: "deworming", label: "Deworming", icon: "repeat" },
    { id: "medication", label: "Medication", icon: "plus" },
    { id: "disease", label: "Illness or injury", icon: "alert" },
    { id: "checkup", label: "Check-up", icon: "check" },
    { id: "weight", label: "Weight", icon: "scale" },
    { id: "note", label: "Note", icon: "file" },
    { id: "death", label: "Death", icon: "x" },
];

export class RecordSheet extends Component {
    static template = "kach_vet.RecordSheet";
    static components = { ...PARTS, Confirm };
    // `animal` is the subject: an animal, or a flock with `path` = "/units/<id>"
    static props = { animal: Object, path: { type: String, optional: true }, hide: { type: Array, optional: true },
                     record: { type: Object, optional: true }, preset: { type: Object, optional: true }, // {type, product_id}
                     onClose: Function, onSaved: Function };
    setup() {
        this.tiles = TILES.filter((t) => !(this.props.hide || []).includes(t.id));
        this.today = today();
        this.clientUuid = uuid();
        this.givers = [{ id: "self", label: "Me" }, { id: "vet", label: "Vet" }, { id: "staff", label: "Farm staff" }];
        this.routes = [["oral", "Oral"], ["im", "Injection (IM)"], ["sc", "Injection (SC)"], ["iv", "Injection (IV)"], ["water", "Drinking water"],
                       ["feed", "Feed"], ["topical", "Topical"], ["spray", "Spray"], ["eye", "Eye drop"]];
        this.frequencies = [["once", "Once"], ["daily", "Once daily"], ["twice", "Twice daily"], ["hours", "Every N hours"], ["days", "Every N days"]];
        const old = this.props.record;
        const form = { date: this.today, product: "", product_id: 0, batch_number: "", given_by: "self", vet_name: "", next_due_date: "",
                       dose: "", route: "", condition: "", notes: "", weight: "", frequency: "", frequency_interval: "", duration_days: "" };
        if (old) {
            for (const key in form) form[key] = old[key] ?? form[key];
            form.product = old.product_id ? "" : old.product_name || "";
            form.product_id = old.product_id || 0;
            for (const key of ["weight", "frequency_interval", "duration_days"]) form[key] = String(form[key] || "");
        }
        if (this.props.preset) form.product_id = this.props.preset.product_id;
        this.state = useState({
            type: old ? old.type : this.props.preset?.type || null, busy: false, errors: {}, problem: "", confirm: null, form,
            products: [], symptoms: [], chosen: old ? old.symptoms.map((s) => s.id) : [], files: [], remind: false,
        });
        const species = this.props.animal.species_id;
        onWillStart(async () => {
            const [products, symptoms] = await Promise.all([
                api.get(`/species/${species}/products`).catch(() => []), api.get(`/species/${species}/symptoms`).catch(() => [])]);
            Object.assign(this.state, { products, symptoms });
        });
    }
    toggle(id) {
        const chosen = this.state.chosen;
        this.state.chosen = chosen.includes(id) ? chosen.filter((c) => c !== id) : [...chosen, id];
    }
    get emergency() {
        return this.state.symptoms.some((s) => s.emergency && this.state.chosen.includes(s.id));
    }
    get callNumber() {
        return session.config.support_phone;
    }
    attach(ev) {
        this.state.files = [...ev.target.files];
    }
    get title() {
        const tile = TILES.find((t) => t.id === this.state.type);
        return tile ? tile.label : "What do you want to record?";
    }
    get usesProduct() {
        return ["vaccination", "deworming", "medication"].includes(this.state.type);
    }
    save(ev) {
        ev.preventDefault();
        const f = this.state.form;
        const id = this.props.animal.id;
        if (this.state.type === "death") {
            guarded(this.state, async (confirm) => {
                await api.post(`/animals/${id}/status`, { status: "deceased", date: f.date, note: f.notes, confirm });
                this.props.onSaved();
            });
            return;
        }
        const body = { ...f, type: this.state.type, client_uuid: this.clientUuid, product_id: f.product_id || null,
                       symptom_ids: this.state.chosen, remind_doses: this.state.remind };
        if (!this.usesProduct) Object.assign(body, { product: "", given_by: null, next_due_date: null });
        const old = this.props.record;
        guarded(this.state, async (confirm) => {
            const record = old
                ? await api.patch(`/events/${old.id}`, { ...body, confirm })
                : await api.post(`${this.props.path || "/animals/" + id}/events`, { ...body, confirm }, uuid());
            if (record.queued) {
                toasts.show(this.state.files.length ? "Saved on this phone. Add the files once it has synced." : "Saved on this phone. It will sync when you reconnect.", { type: "success" });
                return this.props.onSaved();
            }
            for (const file of this.state.files) {
                await upload(`/events/${record.id}/documents`, file);
            }
            const undo = async () => {
                await api.delete(`/events/${record.id}`);
                this.props.onSaved();
            };
            toasts.show(`${record.type_label} saved`, old ? { type: "success" } : { type: "success", actionLabel: "Undo", action: undo, time: 10000 });
            this.props.onSaved(record.id);
        });
    }
}

class AnimalProfile extends Component {
    static template = "kach_vet.AnimalProfile";
    static components = { ...PARTS, Confirm, RecordSheet };
    static props = ["*"];
    setup() {
        this.id = Number(router.current.params.id);
        this.day = day;
        this.tabs = [{ id: "overview", label: "Overview" }, { id: "history", label: "History" }, { id: "weight", label: "Weight" },
                     { id: "documents", label: "Documents" }];
        this.icons = Object.fromEntries(TILES.map((t) => [t.id, t.icon]));
        this.statuses = [["active", "Active"], ["sold", "Sold"], ["deceased", "Deceased"], ["lost", "Lost"], ["transferred", "Transferred"]];
        this.state = useState({
            animal: null, events: [], cursor: null, error: null, tab: "overview", sheet: null, fresh: 0,
            editing: null, kind: "", documents: [], uploading: false, confirmDocument: null,
            busy: false, errors: {}, problem: "", confirm: null,
        });
        this.load();
    }
    go(path) {
        router.go(path);
    }
    async load() {
        this.state.error = null;
        try {
            const [animal, events, documents] = await Promise.all([
                api.get(`/animals/${this.id}`), api.get(`/animals/${this.id}/events`), api.get(`/animals/${this.id}/documents`)]);
            Object.assign(this.state, { animal, documents, events: events.items, cursor: events.next_cursor });
        } catch (error) {
            this.state.error = error;
        }
    }
    async more() {
        const data = await api.get(`/animals/${this.id}/events?cursor=${this.state.cursor}`);
        this.state.events = this.state.events.concat(data.items);
        this.state.cursor = data.next_cursor;
    }
    get kinds() {
        return [...new Map(this.state.events.map((e) => [e.type, e.type_label])).entries()];
    }
    get shown() {
        return this.state.events.filter((e) => !this.state.kind || e.type === this.state.kind);
    }
    open(record = null) {
        this.state.editing = record;
        this.state.sheet = "record";
    }
    async addDocument(ev) {
        const file = ev.target.files[0];
        ev.target.value = "";
        if (!file) return;
        this.state.uploading = true;
        if (await upload(`/animals/${this.id}/documents`, file)) await this.load();
        this.state.uploading = false;
    }
    async removeDocument() {
        const doc = this.state.confirmDocument;
        this.state.confirmDocument = null;
        try {
            await api.delete(`/documents/${doc.id}`);
            this.load();
        } catch (error) {
            toasts.show(error.message, { type: "error" });
        }
    }
    saved(recordId) {
        this.state.sheet = null;
        this.state.fresh = recordId || 0;
        if (recordId) this.state.tab = "history";
        this.load();
    }
    edit() {
        router.go(`/animals/${this.id}/edit`);
    }
    get caption() {
        const a = this.state.animal;
        const sex = { male: "Male", female: "Female" }[a.sex];
        return [a.species_name, a.breed_name, sex && (a.neutered ? `${sex}, neutered` : sex), a.age_label].filter(Boolean).join(" · ");
    }
    /** Weight points, oldest first, mapped into a 320 x 140 drawing. */
    get chart() {
        const rows = this.state.events.filter((e) => e.weight && e.type === "weight").slice().reverse();
        if (rows.length < 2) return { rows, line: "", points: [] };
        const values = rows.map((r) => r.weight);
        const low = Math.min(...values);
        const span = Math.max(...values) - low || 1;
        const points = rows.map((r, i) => ({ id: r.id, x: 12 + (i * 296) / (rows.length - 1), y: 124 - ((r.weight - low) / span) * 104,
                                             label: `${r.weight} kg on ${day(r.date)}` }));
        return { rows, points, line: points.map((p) => `${p.x},${p.y}`).join(" ") };
    }
    changeStatus(status) {
        guarded(this.state, async (confirm) => {
            this.state.animal = await api.post(`/animals/${this.id}/status`, { status, confirm });
            this.state.sheet = null;
            toasts.show("Status updated", { type: "success" });
        });
    }
    async remove() {
        const { id, name } = this.state.animal;
        this.state.sheet = null;
        try {
            await api.delete(`/animals/${id}`);
        } catch (error) {
            toasts.show(error.message, { type: "error" });
            return;
        }
        const undo = async () => {
            await api.post(`/animals/${id}/restore`);
            router.go(`/animals/${id}`);
        };
        toasts.show(`${name} deleted`, { actionLabel: "Undo", action: undo, time: 10000 });
        router.go("/animals", { replace: true });
    }
    async removeEvent(event) {
        try {
            await api.delete(`/events/${event.id}`);
            this.load();
        } catch (error) {
            toasts.show(error.message, { type: "error" });
        }
    }
}

registerRoute("/animals", { component: AnimalList, tab: "care", title: "My Animals" });
registerRoute("/animals/new", { component: AnimalForm, tab: "care", title: "Add animal", back: "/animals" });
registerRoute("/animals/:id/edit", { component: AnimalForm, tab: "care", title: "Edit animal", back: "/animals" });
registerRoute("/animals/:id", { component: AnimalProfile, tab: "care", title: "Animal", back: "/animals" });
