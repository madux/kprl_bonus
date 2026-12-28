/** @odoo-module **/
// My Farm (plan S10-S14): farms, flocks and herds, daily records, vaccination programmes, team.
import { Component, onWillStart, useState } from "@odoo/owl";
import { KachVetIcon } from "../../../shared/kach_vet_icons";
import { Button, EmptyState, ErrorState, Segmented, Sheet, Skeleton, TextField } from "../../components/components";
import { api } from "../../core/api";
import { useCountUp } from "../../core/motion";
import { router, registerRoute } from "../../core/router";
import { session, toasts } from "../../core/state";
import { Confirm, RecordSheet, day, guarded, today, upload, uuid } from "../animals/animals";
import { CareSwitch } from "./care_switch";

const PARTS = { KachVetIcon, Button, EmptyState, ErrorState, Segmented, Sheet, Skeleton, TextField, Confirm };
const FARM_TYPES = [["layers", "Poultry layers"], ["broilers", "Poultry broilers"], ["mixed_poultry", "Mixed poultry"], ["piggery", "Piggery"],
                    ["cattle", "Cattle ranch"], ["dairy", "Dairy"], ["ruminants", "Small ruminants"], ["mixed", "Mixed"]];
const HOUSING = [["deep_litter", "Deep litter"], ["battery", "Battery cage"], ["free_range", "Free range"], ["pen", "Pen"], ["paddock", "Paddock"], ["mixed", "Mixed"]];
const WATER = [["borehole", "Borehole"], ["well", "Well"], ["municipal", "Municipal"], ["river", "River"], ["other", "Other"]];
const CAUSES = [["unknown", "Unknown"], ["disease", "Suspected disease"], ["smothering", "Smothering / crushing"], ["heat", "Heat stress"],
                ["predator", "Predator"], ["injury", "Injury"], ["other", "Other"]];
/** Purposes offered for a species (plan S12). */
const PURPOSES = {
    poultry: [["broiler", "Broilers"], ["layer", "Layers"], ["breeder", "Breeders"], ["cockerel", "Cockerels"]],
    other: [["fattening", "Fattening"], ["breeding", "Breeding"], ["dairy", "Dairy"], ["weaner", "Weaners"], ["grower", "Growers"], ["other", "Other"]],
};
const label = (list, key) => (list.find((row) => row[0] === key) || [])[1] || "";
const manages = (role) => role === "owner" || role === "manager";
const logs = (role) => manages(role) || role === "worker";
const stageLine = (unit) => [unit.age_days !== null && `Day ${unit.age_days}`, unit.species_name, label([...PURPOSES.poultry, ...PURPOSES.other], unit.purpose)]
    .filter(Boolean).join(" · ");

/** Load on mount and on retry; keeps loading and error state in one place. */
class Loader extends Component {
    setup() {
        this.day = day;
        this.id = Number(router.current.params.id) || null;
        this.state = useState({ loading: true, error: null, busy: false, errors: {}, problem: "", confirm: null, ...this.initial() });
        this.load();
    }
    initial() {
        return {};
    }
    async load() {
        this.state.error = null;
        try {
            await this.fetch();
            this.state.loading = false;
        } catch (error) {
            this.state.error = error;
        }
    }
    go(path) {
        router.go(path);
    }
}

class FarmList extends Loader {
    static template = "kach_vet.FarmList";
    static components = { ...PARTS, CareSwitch };
    static props = ["*"];
    initial() {
        return { items: [], cursor: null };
    }
    async fetch() {
        const data = await api.get("/farms");
        Object.assign(this.state, { items: data.items, cursor: data.next_cursor });
    }
    async more() {
        const data = await api.get("/farms?cursor=" + this.state.cursor);
        this.state.items = this.state.items.concat(data.items);
        this.state.cursor = data.next_cursor;
    }
    place(farm) {
        return [farm.town, farm.lga, farm.state_name].filter(Boolean).join(", ");
    }
}

class FarmForm extends Loader {
    static template = "kach_vet.FarmForm";
    static components = PARTS;
    static props = ["*"];
    initial() {
        this.session = useState(session);
        this.types = FARM_TYPES;
        this.housing = HOUSING;
        this.water = WATER;
        this.clientUuid = uuid();
        return { states: [], locating: false, form: { name: "", farm_type: "", state_id: 0, lga: "", town: "", address: "", species_id: 0,
                 housing_type: "", water_source: "", staff_count: "", size_hectares: "", latitude: null, longitude: null, gps_accuracy: null } };
    }
    async fetch() {
        if (!session.config.species.length) await session.loadConfig();
        this.state.states = await api.get("/states");
        if (!this.id) return;
        const farm = await api.get(`/farms/${this.id}`);
        for (const key in this.state.form) this.state.form[key] = farm[key] ?? this.state.form[key];
    }
    locate() {
        if (!navigator.geolocation) return toasts.show("This device cannot share its location.", { type: "error" });
        this.state.locating = true;
        navigator.geolocation.getCurrentPosition(
            ({ coords }) => {
                Object.assign(this.state.form, { latitude: coords.latitude, longitude: coords.longitude, gps_accuracy: Math.round(coords.accuracy) });
                this.state.locating = false;
            },
            () => {
                this.state.locating = false;
                toasts.show("We could not get your location. The state and LGA are enough.", { type: "error" });
            },
            { enableHighAccuracy: true, timeout: 15000 }
        );
    }
    save(ev) {
        ev.preventDefault();
        const f = this.state.form;
        const body = { ...f, state_id: f.state_id || null, species_id: f.species_id || null, client_uuid: this.clientUuid };
        if (f.latitude === null) for (const key of ["latitude", "longitude", "gps_accuracy"]) delete body[key];
        guarded(this.state, async () => {
            const farm = this.id ? await api.patch(`/farms/${this.id}`, body) : await api.post("/farms", body, uuid());
            toasts.show(`${farm.name} saved`, { type: "success" });
            router.go(`/farms/${farm.id}`, { replace: true });
        });
    }
}

class FarmDetail extends Loader {
    static template = "kach_vet.FarmDetail";
    static components = PARTS;
    static props = ["*"];
    initial() {
        this.tabs = [{ id: "units", label: "Flocks" }, { id: "team", label: "Team" }, { id: "visits", label: "Visits" },
                     { id: "photos", label: "Photos" }, { id: "info", label: "Info" }];
        this.roles = [["manager", "Manager"], ["worker", "Worker"], ["viewer", "Viewer"]];
        useCountUp("alive", () => this.state.farm?.alive);
        return { farm: null, members: [], tab: "units", sheet: null, phone: "", role: "worker", uploading: false };
    }
    async fetch() {
        const [farm, members] = await Promise.all([api.get(`/farms/${this.id}`), api.get(`/farms/${this.id}/members`)]);
        Object.assign(this.state, { farm, members });
    }
    place() {
        const { town, lga, state_name } = this.state.farm;
        return [town, lga, state_name].filter(Boolean).join(", ");
    }
    manages() {
        return manages(this.state.farm.role);
    }
    logs() {
        return logs(this.state.farm.role);
    }
    caption(unit) {
        return stageLine(unit);
    }
    info() {
        const f = this.state.farm;
        return [["Type", label(FARM_TYPES, f.farm_type)], ["Address", f.address], ["Housing", label(HOUSING, f.housing_type)],
                ["Water", label(WATER, f.water_source)], ["Staff", f.staff_count], ["Size", f.size_hectares && `${f.size_hectares} ha`],
                ["Location", f.latitude && `${f.latitude.toFixed(5)}, ${f.longitude.toFixed(5)} (± ${Math.round(f.gps_accuracy || 0)} m)`]]
            .filter((row) => row[1]);
    }
    invite(ev) {
        ev.preventDefault();
        guarded(this.state, async () => {
            this.state.members = await api.post(`/farms/${this.id}/members`, { phone: this.state.phone, role: this.state.role });
            this.state.sheet = null;
            this.state.phone = "";
            if (this.state.members.some((m) => m.sms_failed)) {
                toasts.show("Saved, but the SMS could not be sent. Remove them and invite again to retry.", { type: "error", time: 8000 });
            } else {
                toasts.show("Invitation sent by SMS", { type: "success" });
            }
        });
    }
    async removeMember(member) {
        try {
            await api.delete(`/members/${member.id}`);
            this.load();
        } catch (error) {
            toasts.show(error.message, { type: "error" });
        }
    }
    async addPhoto(ev) {
        const file = ev.target.files[0];
        ev.target.value = "";
        if (!file) return;
        this.state.uploading = true;
        if (await upload(`/farms/${this.id}/documents`, file)) await this.load();
        this.state.uploading = false;
    }
    async remove() {
        const { id, name } = this.state.farm;
        try {
            await api.delete(`/farms/${id}`);
        } catch (error) {
            toasts.show(error.message, { type: "error" });
            return;
        }
        const undo = async () => {
            await api.post(`/farms/${id}/restore`);
            router.go(`/farms/${id}`);
        };
        toasts.show(`${name} deleted`, { actionLabel: "Undo", action: undo, time: 10000 });
        router.go("/farms", { replace: true });
    }
}

class UnitForm extends Loader {
    static template = "kach_vet.UnitForm";
    static components = PARTS;
    static props = ["*"];
    initial() {
        this.session = useState(session);
        this.today = today();
        this.clientUuid = uuid();
        this.editing = router.current.route.pattern === "/units/:id/edit";
        return { step: 1, breeds: [], named: false, form: { species_id: 0, breed_id: 0, purpose: "", name: "", house_label: "",
                 start_date: this.today, age_at_start_days: "1", initial_count: "", supplier: "", feed_brand: "" } };
    }
    async fetch() {
        if (!session.config.species.length) await session.loadConfig();
        if (!this.editing) return;
        const unit = await api.get(`/units/${this.id}`);
        for (const key in this.state.form) this.state.form[key] = unit[key] ?? this.state.form[key];
        for (const key of ["initial_count", "age_at_start_days"]) this.state.form[key] = String(this.state.form[key]);
        this.state.named = true;
        await this.loadBreeds();
    }
    async loadBreeds() {
        this.state.breeds = await api.get(`/species/${this.state.form.species_id}/breeds`).catch(() => []);
    }
    get species() {
        return this.session.config.species.find((s) => s.id === this.state.form.species_id);
    }
    get purposes() {
        return this.species ? PURPOSES[this.species.kind === "poultry" ? "poultry" : "other"] : [];
    }
    pick(id) {
        Object.assign(this.state.form, { species_id: id, breed_id: 0, purpose: "" });
        this.suggest();
        this.loadBreeds();
    }
    setPurpose(key) {
        this.state.form.purpose = key;
        this.suggest();
    }
    /** "Broilers – Dec 2026", until the user types their own. */
    suggest() {
        if (this.state.named) return;
        const what = label(this.purposes, this.state.form.purpose) || this.species?.name || "";
        const when = new Date().toLocaleDateString("en-GB", { month: "short", year: "numeric" });
        this.state.form.name = what ? `${what} – ${when}` : "";
    }
    rename(value) {
        this.state.named = true;
        this.state.form.name = value;
    }
    next() {
        if (!this.state.form.species_id || !this.state.form.name) {
            this.state.problem = "Choose a species and give it a name.";
            return;
        }
        this.state.problem = "";
        this.state.step = 2;
    }
    save(ev) {
        ev.preventDefault();
        if (this.state.step === 1) return this.next();
        const body = { ...this.state.form, breed_id: this.state.form.breed_id || null, client_uuid: this.clientUuid };
        guarded(this.state, async () => {
            const unit = this.editing ? await api.patch(`/units/${this.id}`, body) : await api.post(`/farms/${this.id}/units`, body, uuid());
            toasts.show(`${unit.name} saved`, { type: "success" });
            router.go(`/units/${unit.id}${this.editing ? "" : "?programme=1"}`, { replace: true });
        });
    }
}

class UnitDetail extends Loader {
    static template = "kach_vet.UnitDetail";
    static components = { ...PARTS, RecordSheet };
    static props = ["*"];
    initial() {
        this.ranges = [{ id: "7", label: "7 days" }, { id: "30", label: "30 days" }, { id: "all", label: "All" }];
        this.reasons = [["sold", "Sold out"], ["disease", "Depopulated after disease"], ["moved", "Moved"], ["other", "Other"]];
        useCountUp("alive", () => this.state.unit?.alive);
        return { unit: null, stats: null, days: [], events: [], range: "30", metric: "mortality", sheet: null, programmes: [],
                 programme: 0, done: [], remind: true, reason: "sold" };
    }
    async fetch() {
        const [unit, stats, days, events] = await Promise.all([
            api.get(`/units/${this.id}`), api.get(`/units/${this.id}/stats?days=${this.state.range}`),
            api.get(`/units/${this.id}/records`), api.get(`/units/${this.id}/events`)]);
        Object.assign(this.state, { unit, stats, days: days.items, events: events.items });
        if (router.current.query.programme && manages(unit.role)) {
            // offered once, right after the flock is added: drop the flag so coming back does not reopen it
            delete router.current.query.programme;
            window.history.replaceState(window.history.state, "", window.location.pathname);
            await this.openProgrammes(true);
        }
    }
    async range(value) {
        this.state.range = value;
        this.state.stats = await api.get(`/units/${this.id}/stats?days=${value}`);
    }
    manages() {
        return manages(this.state.unit.role);
    }
    logs() {
        return logs(this.state.unit.role) && this.state.unit.status === "active";
    }
    caption() {
        return stageLine(this.state.unit);
    }
    /** After 18:00 with nothing logged (plan S13). */
    get late() {
        return this.logs() && !this.state.unit.logged_today && new Date().getHours() >= 18;
    }
    get tiles() {
        const s = this.state.stats;
        return [["Cumulative mortality", `${s.mortality_rate}%`], ["Deaths, last 7 days", s.mortality_week], ["Feed used", s.feed_kg && `${s.feed_kg} kg`],
                ["Feed per bird", s.feed_per_bird_kg && `${s.feed_per_bird_kg} kg`], ["Average weight", s.avg_weight_g && `${s.avg_weight_g} g`],
                ["FCR (estimate)", s.fcr], ["Laying today", s.laying_today && `${s.laying_today}%`], ["Laying, 7-day average", s.laying_week && `${s.laying_week}%`],
                ["Eggs this week", s.eggs_week]].filter((row) => row[1] !== null && row[1] !== undefined && row[1] !== false);
    }
    get metrics() {
        const list = [{ id: "mortality", label: "Deaths" }, { id: "weight_g", label: "Weight" }];
        if (this.state.unit.purpose === "layer") list.push({ id: "eggs", label: "Eggs" });
        return list;
    }
    get bars() {
        const rows = this.state.stats.series.filter((r) => this.state.metric !== "weight_g" || r.weight_g);
        const top = Math.max(1, ...rows.map((r) => r[this.state.metric]));
        const width = 320 / Math.max(rows.length, 14);
        return rows.map((r, i) => ({ id: r.date, x: i * width + 1, w: Math.max(width - 2, 1), h: (r[this.state.metric] / top) * 120,
                                     label: `${day(r.date)}: ${r[this.state.metric]}` }));
    }
    async openProgrammes(quiet = false) {
        const unit = this.state.unit;
        this.state.programmes = await api.get(`/programmes?species=${unit.species_id}&purpose=${unit.purpose || ""}`);
        if (quiet && !this.state.programmes.length) return;
        this.state.programme = 0;
        this.state.sheet = "programme";
    }
    get lines() {
        const chosen = this.state.programmes.find((p) => p.id === this.state.programme);
        const unit = this.state.unit;
        if (!chosen || !unit.start_date) return [];
        return chosen.lines.map((line) => {
            const date = new Date(unit.start_date + "T00:00:00");
            date.setDate(date.getDate() + line.day_of_age - unit.age_at_start_days);
            const iso = date.toLocaleDateString("en-CA");
            return { ...line, date: iso, past: iso < today() };
        });
    }
    choose(id) {
        this.state.programme = id;
        this.state.done = this.lines.filter((line) => line.past).map((line) => line.id); // to confirm or untick
    }
    tick(id) {
        const done = this.state.done;
        this.state.done = done.includes(id) ? done.filter((d) => d !== id) : [...done, id];
    }
    apply() {
        guarded(this.state, async () => {
            const result = await api.post(`/units/${this.id}/apply-programme`,
                { programme_id: this.state.programme, done_line_ids: this.state.done, reminders: this.state.remind });
            this.state.sheet = null;
            toasts.show(`${result.reminders} reminders created`, { type: "success" });
            await this.load();
        });
    }
    close() {
        guarded(this.state, async (confirm) => {
            await api.post(`/units/${this.id}/close`, { reason: this.state.reason, confirm });
            this.state.sheet = null;
            await this.load();
        });
    }
    recorded() {
        this.state.sheet = null;
        this.load();
    }
}

class DailyForm extends Loader {
    static template = "kach_vet.DailyForm";
    static components = PARTS;
    static props = ["*"];
    initial() {
        this.causes = CAUSES;
        this.counters = [["mortality", "Deaths"], ["culls", "Culls"], ["sold", "Sold"], ["added", "Added"]];
        this.today = today();
        return { unit: null, exists: false, alert: null, next: null, form: this.blank(router.current.query.date || this.today) };
    }
    blank(date) {
        return { date, mortality: 0, mortality_cause: "", culls: 0, sold: 0, added: 0, feed_kg: "", water_litres: "", eggs_collected: "",
                 eggs_cracked: "", avg_weight_g: "", weighed_count: "", notes: "" };
    }
    async fetch() {
        this.state.unit = await api.get(`/units/${this.id}`);
        await this.pick(this.state.form.date);
    }
    /** A date that already has a record loads it for editing. */
    async pick(date) {
        const saved = date && (await api.get(`/units/${this.id}/records?date=${date}`));
        const form = this.blank(date);
        if (saved) for (const key in form) form[key] = typeof form[key] === "number" ? saved[key] : String(saved[key] || "");
        Object.assign(this.state, { form, exists: Boolean(saved), errors: {}, problem: "" });
    }
    step(key, by) {
        this.state.form[key] = Math.max(0, (Number(this.state.form[key]) || 0) + by);
    }
    save(ev) {
        ev.preventDefault();
        guarded(this.state, async (confirm) => {
            const saved = await api.post(`/units/${this.id}/records`, { ...this.state.form, confirm });
            if (saved.queued) {
                toasts.show("Saved on this phone. It will sync when you reconnect.", { type: "success" });
                return router.back(`/units/${this.id}`);
            }
            this.state.next = saved.next_unit_id;
            toasts.show("Record saved", { type: "success" });
            if (saved.alert) this.state.alert = saved.alert;
            else if (!saved.next_unit_id) router.back(`/units/${this.id}`);
            else this.state.saved = true;
        });
    }
    nextUnit() {
        router.go(`/units/${this.state.next}/records/new`, { replace: true });
    }
    get phone() {
        return session.config.support_phone;
    }
    done() {
        router.back(`/units/${this.id}`);
    }
}

class Invite extends Component {
    static template = "kach_vet.Invite";
    static components = PARTS;
    static props = ["*"];
    setup() {
        this.state = useState({ busy: false, problem: "" });
    }
    async accept() {
        this.state.busy = true;
        this.state.problem = "";
        try {
            const data = await api.post(`/farm-invites/${router.current.params.token}/accept`);
            router.go(`/farms/${data.farm_id}`, { replace: true });
        } catch (error) {
            this.state.problem = error.message;
        }
        this.state.busy = false;
    }
}

registerRoute("/farms", { component: FarmList, tab: "care", title: "My Farm" });
registerRoute("/farms/new", { component: FarmForm, tab: "care", title: "Add farm", back: "/farms" });
registerRoute("/farms/:id/edit", { component: FarmForm, tab: "care", title: "Edit farm", back: "/farms" });
registerRoute("/farms/:id", { component: FarmDetail, tab: "care", title: "Farm", back: "/farms" });
registerRoute("/farms/:id/units/new", { component: UnitForm, tab: "care", title: "Add flock or herd", back: "/farms" });
registerRoute("/units/:id/edit", { component: UnitForm, tab: "care", title: "Edit flock or herd", back: "/farms" });
registerRoute("/units/:id", { component: UnitDetail, tab: "care", title: "Flock", back: "/farms" });
registerRoute("/units/:id/records/new", { component: DailyForm, tab: "care", title: "Daily record", back: "/farms" });
registerRoute("/farm-invites/:token", { component: Invite, title: "Invitation", back: "/" });
