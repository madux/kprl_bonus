/** @odoo-module **/
// Booking and managing appointments (plan "Phase 2").
import { Component, onWillUnmount, useState } from "@odoo/owl";
import { KachVetIcon } from "../../../shared/kach_vet_icons";
import { Button, EmptyState, ErrorState, Segmented, Skeleton } from "../../components/components";
import { api } from "../../core/api";
import { calls } from "../../core/calls";
import { router, registerRoute } from "../../core/router";
import { toasts } from "../../core/state";
import { naira } from "../shop/shop";

const PARTS = { KachVetIcon, Button, EmptyState, ErrorState, Segmented, Skeleton };
const lagos = (options) => new Intl.DateTimeFormat("en-GB", { timeZone: "Africa/Lagos", ...options });
const dayKey = (iso) => lagos({ year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date(iso));
const clock = (iso) => lagos({ hour: "2-digit", minute: "2-digit" }).format(new Date(iso));
const when = (iso) => lagos({ weekday: "short", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }).format(new Date(iso));
const requestId = () => (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`);
const fail = (error) => toasts.show(error.message, { type: "error" });

class Loader extends Component {
    setup() {
        this.naira = naira;
        this.clock = clock;
        this.when = when;
        this.state = useState({ data: null, error: null, busy: false });
        this.load();
    }
    async load() {
        this.state.error = null;
        try {
            this.state.data = await this.fetch();
        } catch (error) {
            this.state.error = error;
        }
    }
    go(path) {
        router.go(path);
    }
}

class Appointments extends Loader {
    static template = "kach_vet.Appointments";
    static components = PARTS;
    static props = ["*"];
    fetch() {
        return api.get("/appointments");
    }
}

class NewAppointment extends Loader {
    static template = "kach_vet.NewAppointment";
    static components = PARTS;
    static props = ["*"];
    setup() {
        this.caseId = Number(router.current.query.case) || null;
        this.form = useState({ type: "phone", farm: null, day: null, slot: null, note: "" });
        this.key = requestId();
        super.setup();
    }
    fetch() {
        const query = new URLSearchParams();
        if (this.caseId) query.set("consultation_id", this.caseId);
        if (this.form.farm) query.set("farm_id", this.form.farm);
        return api.get("/appointments/options?" + query);
    }
    get types() {
        return this.state.data.types.map((t) => ({ id: t.id, label: t.label }));
    }
    get fee() {
        return this.state.data.types.find((t) => t.id === this.form.type).fee_kobo;
    }
    get days() {
        const days = new Map();
        for (const slot of this.state.data.slots.filter((s) => s.types.includes(this.form.type))) {
            const key = dayKey(slot.start);
            if (!days.has(key)) {
                const date = new Date(slot.start);
                days.set(key, { key, weekday: lagos({ weekday: "short" }).format(date), date: lagos({ day: "numeric", month: "short" }).format(date), slots: [] });
            }
            days.get(key).slots.push(slot);
        }
        return [...days.values()];
    }
    get day() {
        return this.days.find((d) => d.key === this.form.day) || this.days[0];
    }
    get chosen() {
        return this.state.data.slots.find((s) => s.id === this.form.slot && s.types.includes(this.form.type));
    }
    pickType(type) {
        this.form.type = type;
        this.form.slot = null;
    }
    async pickFarm(id) {
        this.form.farm = Number(id) || null;
        this.form.slot = null;
        await this.load();
    }
    async book() {
        this.state.busy = true;
        try {
            const result = await api.post("/appointments", {
                slot_id: this.form.slot, type: this.form.type, note: this.form.note,
                farm_id: this.form.type === "visit" ? this.state.data.farm_id : null, consultation_id: this.caseId,
            }, this.key);
            if (result.pay_url) return window.location.assign(result.pay_url);
            toasts.show("Appointment booked", { type: "success" });
            return router.go("/appointments/" + result.id);
        } catch (error) {
            this.key = requestId();
            fail(error);
            this.form.slot = null;
            await this.load();
        }
        this.state.busy = false;
    }
}

class AppointmentDetail extends Loader {
    static template = "kach_vet.AppointmentDetail";
    static components = PARTS;
    static props = ["*"];
    setup() {
        this.id = Number(router.current.params.id);
        this.calls = useState(calls);
        super.setup();
        // the join button appears by itself when the time comes
        const watch = setInterval(() => document.visibilityState === "visible" && this.state.data?.type === "video" && this.state.data.status === "booked" && this.load(), 30000);
        onWillUnmount(() => clearInterval(watch));
        const back = (ev) => ev.persisted && this.load();
        window.addEventListener("pageshow", back);
        onWillUnmount(() => window.removeEventListener("pageshow", back));
    }
    async fetch() {
        const found = await api.get(`/appointments/${this.id}`);
        // still unpaid: ask the server to ask Paystack
        return found.can_pay ? api.post(`/appointments/${this.id}/verify`, {}).catch(() => found) : found;
    }
    async act(action) {
        this.state.busy = true;
        try {
            const result = await api.post(`/appointments/${this.id}/${action}`, {});
            if (result.pay_url) return window.location.assign(result.pay_url);
            this.state.data = result;
        } catch (error) {
            fail(error);
            await this.load();
        }
        this.state.busy = false;
    }
}

registerRoute("/appointments", { component: Appointments, tab: "vet", title: "Appointments", back: "/vet" });
registerRoute("/appointments/new", { component: NewAppointment, tab: "vet", title: "Book", back: "/appointments" });
registerRoute("/appointments/:id", { component: AppointmentDetail, tab: "vet", title: "Appointment", back: "/appointments" });
