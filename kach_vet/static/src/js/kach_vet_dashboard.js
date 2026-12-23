/** @odoo-module **/
/* KACH VetCare home dashboard (client action kach_vet_dashboard). */
import { onWillStart, useState, markup } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { KachVetBase, KACH_VET_PALETTE, colChart, donut, hbars } from "./kach_vet_core";

export class KachVetDashboard extends KachVetBase {
    static template = "kach_vet.KachVetDashboard";
    setup() {
        super.setup();
        this.state = useState({ d: null, qa: false });
        onWillStart(() => this.load());
    }
    async load() {
        this.state.d = await this.orm.call("kach_vet.dashboard", "kach_vet_dashboard", []);
    }
    get greeting() {
        const h = new Date().getHours();
        return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
    }
    get firstName() {
        return (this.state.d.user || "").split(" ")[0];
    }
    get tiles() {
        const k = this.state.d.kpis;
        return [
            { c: "#e0569f", i: "users", v: k.customers, l: "Customers", go: "kach_vet.action_kach_vet_customers" },
            { c: "#059669", i: "home", v: k.farms, l: `Farms · ${k.headcount} head`, go: "kach_vet.action_kach_vet_farms" },
            { c: "#7C3AED", i: "target", v: k.animals, l: "Animal profiles", go: "kach_vet.action_kach_vet_animals" },
            { c: "#2563EB", i: "inbox", v: k.open_cases, l: `Open cases · ${k.unassigned} new`, go: "kach_vet.action_kach_vet_consultations" },
            { c: "#D97706", i: "shield", v: k.approvals, l: "Awaiting approval", go: "attention:approvals" },
            { c: "#0F766E", i: "bell", v: k.reminders, l: "Reminders due in 7 days", go: "kach_vet.action_kach_vet_reminders" },
        ];
    }
    tile(t) {
        if (t.go.startsWith("attention:")) {
            return this.attention({ key: t.go.split(":")[1] });
        }
        return this.open(t.go);
    }
    async attention(a) {
        const act = await this.orm.call("kach_vet.dashboard", "kach_vet_attention_action", [a.key]);
        return this.action.doAction(act);
    }
    quickNew(model, context = {}) {
        this.state.qa = false;
        return this.action.doAction({ type: "ir.actions.act_window", res_model: model, views: [[false, "form"]], target: "current", context });
    }
    get trendChart() {
        return colChart(this.state.d.trend, { sym: "", height: 230 });
    }
    get speciesDonut() {
        const items = this.state.d.species.map((s, i) => ({ ...s, color: KACH_VET_PALETTE[i % KACH_VET_PALETTE.length] }));
        const total = items.reduce((a, b) => a + b.value, 0);
        return donut(items, { size: 150, center: `${total.toLocaleString()} head` });
    }
    bars(list, color) {
        return hbars(list, { color, fmt: (v) => v });
    }
    openCase(w) {
        return this.openRecord("kach_vet.consultation", w.id);
    }
    openApproval(a) {
        const ctx = a.model === "product.template" ? { form_view_ref: "kach_vet.kach_vet_product_form" } : {};
        return this.action.doAction({ type: "ir.actions.act_window", res_model: a.model, res_id: a.id, views: [[false, "form"]], target: "current", context: ctx });
    }
    openProduct(p) {
        return this.openApproval({ model: "product.template", id: p.id });
    }
    openArticle(a) {
        return this.openRecord("kach_vet.article", a.id);
    }
    urgencyCls(u) {
        return u === "emergency" ? "kach_vet_red" : u === "urgent" ? "kach_vet_amber" : "kach_vet_grey";
    }
    empty(text) {
        return markup(`<div class="kach_vet_empty kach_vet_small"><b>${text}</b></div>`);
    }
}
registry.category("actions").add("kach_vet_dashboard", KachVetDashboard);
