/** @odoo-module **/
// Orders offered to a distributor, and the ones they are fulfilling (plan "Distributor routing").
import { onMounted, onWillUnmount, useState } from "@odoo/owl";
import { KachVetIcon } from "../../../shared/kach_vet_icons";
import { Button, EmptyState, ErrorState, Segmented, Sheet, Skeleton, TextField } from "../../components/components";
import { api } from "../../core/api";
import { router, registerRoute } from "../../core/router";
import { session, toasts } from "../../core/state";
import { span } from "../pro/pro";
import { Loader } from "../shop/shop";

const PARTS = { KachVetIcon, Button, EmptyState, ErrorState, Segmented, Sheet, Skeleton, TextField };
const POLL_MS = 30000;
const EMPTY = { new: "No orders to confirm", active: "No orders in progress", done: "No delivered orders yet" };
const SOURCES = [
    { id: "own", title: "My own stock", text: "You pack and send it. KPRL settles with you afterwards." },
    { id: "kprl", title: "KPRL's warehouse", text: "KPRL packs and sends it. You confirm the delivery." },
];

class Distributor extends Loader {
    static template = "kach_vet.Distributor";
    static components = PARTS;
    static props = ["*"];
    setup() {
        this.session = useState(session);
        this.view = useState({ queue: router.current.query.queue || "new" });
        super.setup();
        let timer;
        onMounted(() => (timer = setInterval(() => document.visibilityState === "visible" && this.refresh(), POLL_MS)));
        onWillUnmount(() => clearInterval(timer));
    }
    async fetch() {
        if (!session.user?.distributor) return null;
        const queue = this.view.queue;
        const data = await api.get("/distributor/orders?queue=" + queue);
        return queue === this.view.queue ? data : this.state.data; // another tab was chosen meanwhile
    }
    async refresh() {
        try {
            this.state.data = await this.fetch();
        } catch {
            // keep what is shown; the next round tries again
        }
    }
    get tabs() {
        const counts = this.state.data?.counts || {};
        const label = (text, count) => (count ? `${text} (${count})` : text);
        return [{ id: "new", label: label("New", counts.new) }, { id: "active", label: label("Active", counts.active) }, { id: "done", label: "Delivered" }];
    }
    get empty() {
        return EMPTY[this.view.queue];
    }
    pick(queue) {
        this.view.queue = queue;
        if (this.state.data) this.state.data = { ...this.state.data, items: null };
        this.load();
    }
    left(order) {
        const ms = new Date(order.until) - new Date();
        return ms > 0 ? `${span(ms)} left` : "Time is up";
    }
    soon(order) {
        return new Date(order.until) - new Date() < 2 * 3600 * 1000;
    }
}

class DistributorOrder extends Loader {
    static template = "kach_vet.DistributorOrder";
    static components = PARTS;
    static props = ["*"];
    setup() {
        this.id = Number(router.current.params.id);
        this.sources = SOURCES;
        this.form = useState({ source: "", sheet: null, reason: "", error: "" });
        super.setup();
    }
    async fetch() {
        const order = await api.get(`/distributor/orders/${this.id}`);
        document.title = `${order.name} · KachCare`;
        return order;
    }
    get stepLabel() {
        return { packed: "Mark as packed", dispatched: "Mark as sent", delivered: this.state.data.fulfilment === "pickup" ? "The customer has collected it" : "Mark as delivered" };
    }
    get next() {
        return this.state.data.steps.find((step) => step !== "release");
    }
    until(iso) {
        return new Date(iso).toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    }
    open(sheet) {
        Object.assign(this.form, { sheet, reason: "", error: "" });
    }
    async act(step, body = {}) {
        this.state.busy = true;
        try {
            const result = await api.post(`/distributor/orders/${this.id}/${step}`, body);
            if (step === "decline" || step === "release") {
                toasts.show(step === "decline" ? "Order declined" : "Order given back");
                return router.go("/distributor");
            }
            this.state.data = result;
            if (step === "confirm") toasts.show("The order is yours", { type: "success" });
        } catch (error) {
            if (error.fields?.reason) this.form.error = error.fields.reason;
            else {
                toasts.show(error.message, { type: "error" });
                if (error.code === "conflict") await this.load();
            }
        }
        this.state.busy = false;
    }
}

registerRoute("/distributor", { component: Distributor, title: "Distributor orders", tab: "distributor" });
registerRoute("/distributor/orders/:id", { component: DistributorOrder, title: "Order", back: "/distributor", tab: "distributor" });
