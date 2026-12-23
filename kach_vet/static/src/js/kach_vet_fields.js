/** @odoo-module **/
/* Field widgets drawn the way the design draws fields. All prefixed kach_vet_. */
import { Component, onMounted, onWillUnmount, onWillStart, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { BooleanToggleField, booleanToggleField } from "@web/views/fields/boolean_toggle/boolean_toggle_field";
import { KachVetIcon, initials } from "./kach_vet_core";

const fields = registry.category("fields");

export const KACH_VET_STATUS = {
    Draft: "grey", Pending: "amber", Approved: "blue", Applied: "green", Rejected: "red", Withdrawn: "grey",
    Open: "green", Submitted: "blue", Published: "green", Withheld: "red", Released: "grey", Posted: "blue",
    Active: "green", Inactive: "grey", Closed: "grey", "Written off": "red", "In arrears": "red", Disbursed: "blue",
    Accepted: "green", Declined: "red", Waiting: "amber", Skipped: "grey", Suspended: "amber", Exited: "grey",
    Below: "red", Within: "green", Above: "amber", Held: "amber", Paid: "green", Missed: "red", Upcoming: "grey",
    Due: "amber", Settled: "green", "On leave": "amber", "Notice period": "amber", Restructured: "violet", Declared: "green",
    New: "violet", Assigned: "blue", "In progress": "blue", "Waiting customer": "amber", Done: "green", Cancelled: "grey",
    Scheduled: "blue", Sent: "violet", "In review": "amber", Retired: "grey", Archived: "grey", Sold: "grey", Deceased: "red",
    Normal: "grey", Urgent: "amber", Emergency: "red",
    Contribution: "green", Withdrawal: "red", Dividend: "violet", "Entry fee": "grey", Refund: "blue", Payout: "blue",
};

export class KachVetStatusField extends Component {
    static template = "kach_vet.KachVetStatusField";
    static props = { ...standardFieldProps };
    get label() {
        const value = this.props.record.data[this.props.name];
        const field = this.props.record.fields[this.props.name];
        if (field.type === "selection") {
            const opt = (field.selection || []).find((o) => o[0] === value);
            return opt ? opt[1] : "";
        }
        if (field.type === "boolean") return value ? "Active" : "Inactive";
        if (field.type === "many2one") return value ? (Array.isArray(value) ? value[1] : value.display_name) || "" : "";
        return value ? String(value) : "";
    }
    get cls() {
        const key = Object.keys(KACH_VET_STATUS).find((k) => this.label === k || this.label.startsWith(k + " "));
        return "kach_vet_" + (KACH_VET_STATUS[key] || "grey");
    }
}
fields.add("kach_vet_status", { component: KachVetStatusField, supportedTypes: ["selection", "char", "boolean"] });

export class KachVetTagField extends KachVetStatusField {
    static template = "kach_vet.KachVetTagField";
}
fields.add("kach_vet_tag", { component: KachVetTagField, supportedTypes: ["selection", "char", "boolean", "many2one"] });

export class KachVetPersonField extends Component {
    static template = "kach_vet.KachVetPersonField";
    static props = { ...standardFieldProps, sub: { type: String, optional: true } };
    get value() {
        const v = this.props.record.data[this.props.name];
        if (!v) return null;
        if (Array.isArray(v)) return { id: v[0], name: v[1] };
        if (typeof v === "object") return { id: v.id, name: v.display_name || v.name };
        return { id: v, name: String(v) };
    }
    get sub() {
        const v = this.props.sub ? this.props.record.data[this.props.sub] : "";
        return Array.isArray(v) ? v[1] : v || "";
    }
    get initials() {
        return initials(this.value && this.value.name);
    }
    get color() {
        const colors = ["#2563EB", "#7C3AED", "#DB2777", "#0891B2", "#059669", "#D97706", "#DC2626", "#4F46E5"];
        let s = 0;
        for (const ch of String((this.value && this.value.name) || "?")) s += ch.charCodeAt(0);
        return colors[s % colors.length];
    }
}
fields.add("kach_vet_person", {
    component: KachVetPersonField,
    supportedTypes: ["many2one", "char"],
    extractProps: ({ options }) => ({ sub: options.sub }),
});

export class KachVetSubField extends Component {
    static template = "kach_vet.KachVetSubField";
    static props = { ...standardFieldProps, sub: { type: String, optional: true }, mono: { type: Boolean, optional: true } };
    get value() {
        const v = this.props.record.data[this.props.name];
        if (Array.isArray(v)) return v[1];
        if (v && typeof v === "object") return v.display_name || "";
        return v === false || v === null || v === undefined ? "" : v;
    }
    get sub() {
        if (!this.props.sub) return "";
        const v = this.props.record.data[this.props.sub];
        if (Array.isArray(v)) return v[1];
        if (v && typeof v === "object") return v.display_name || "";
        return v || "";
    }
}
fields.add("kach_vet_sub", {
    component: KachVetSubField,
    supportedTypes: ["char", "text", "many2one", "selection", "integer", "float"],
    extractProps: ({ options }) => ({ sub: options.sub, mono: !!options.mono }),
});

export class KachVetToggleField extends BooleanToggleField {
    static template = "kach_vet.KachVetToggleField";
    get on() {
        return !!this.props.record.data[this.props.name];
    }
    flip() {
        if (!this.props.readonly) this.onChange(!this.on);
    }
}
fields.add("kach_vet_toggle", { ...booleanToggleField, component: KachVetToggleField });

export class KachVetSquareField extends KachVetToggleField {
    static template = "kach_vet.KachVetSquareField";
}
fields.add("kach_vet_square", { ...booleanToggleField, component: KachVetSquareField });

/* many2many shown as the design's row of chips (every option visible, click to toggle) */
export class KachVetChipsField extends Component {
    static template = "kach_vet.KachVetChipsField";
    static props = { ...standardFieldProps, domain: { type: [Array, Function], optional: true }, counts: { type: Boolean, optional: true } };
    setup() {
        this.orm = useService("orm");
        this.state = useState({ options: [] });
        onWillStart(() => this.load());
    }
    async load() {
        const relation = this.props.record.fields[this.props.name].relation;
        let domain = this.props.domain || [];
        if (typeof domain === "function") domain = domain();
        const res = await this.orm.call(relation, "name_search", ["", domain], { limit: 200 });
        this.state.options = res.map((r) => ({ id: r[0], name: r[1] }));
    }
    get list() {
        return this.props.record.data[this.props.name];
    }
    isOn(id) {
        return this.list.currentIds.includes(id);
    }
    async pick(opt) {
        if (this.props.readonly) return;
        if (this.isOn(opt.id)) await this.list.addAndRemove({ remove: [opt.id] });
        else await this.list.addAndRemove({ add: [opt.id] });
    }
}
fields.add("kach_vet_chips", {
    component: KachVetChipsField,
    supportedTypes: ["many2many"],
    relatedFields: [{ name: "display_name", type: "char" }],
    extractProps: (fieldInfo, dynamicInfo) => ({ domain: dynamicInfo.domain }),
});

/* many2many as a searchable multi-select dropdown (long lists) */
export class KachVetMany2ManyField extends Component {
    static template = "kach_vet.KachVetMany2ManyField";
    static components = { KachVetIcon };
    static props = { ...standardFieldProps, domain: { type: [Array, Function], optional: true }, placeholder: { type: String, optional: true } };
    setup() {
        this.orm = useService("orm");
        this.root = useRef("root");
        this.state = useState({ open: false, q: "", options: [], loading: false });
        this.onDoc = (ev) => {
            if (this.state.open && this.root.el && !this.root.el.contains(ev.target)) this.state.open = false;
        };
        onMounted(() => document.addEventListener("mousedown", this.onDoc, true));
        onWillUnmount(() => document.removeEventListener("mousedown", this.onDoc, true));
    }
    get list() {
        return this.props.record.data[this.props.name];
    }
    get selected() {
        return this.list.records.map((r) => ({ id: r.resId, name: r.data.display_name }));
    }
    get filtered() {
        const q = this.state.q.toLowerCase();
        return this.state.options.filter((o) => !q || o.name.toLowerCase().includes(q));
    }
    isOn(id) {
        return this.list.currentIds.includes(id);
    }
    async toggleOpen() {
        if (this.props.readonly) return;
        this.state.open = !this.state.open;
        if (this.state.open) {
            this.state.loading = true;
            const relation = this.props.record.fields[this.props.name].relation;
            let domain = this.props.domain || [];
            if (typeof domain === "function") domain = domain();
            const res = await this.orm.call(relation, "name_search", ["", domain], { limit: 300 });
            this.state.options = res.map((r) => ({ id: r[0], name: r[1] }));
            this.state.loading = false;
        }
    }
    async pick(opt) {
        if (this.isOn(opt.id)) await this.list.addAndRemove({ remove: [opt.id] });
        else await this.list.addAndRemove({ add: [opt.id] });
    }
    async remove(id) {
        if (!this.props.readonly) await this.list.addAndRemove({ remove: [id] });
    }
}
fields.add("kach_vet_m2m", {
    component: KachVetMany2ManyField,
    supportedTypes: ["many2many"],
    relatedFields: [{ name: "display_name", type: "char" }],
    extractProps: ({ attrs, options }, dynamicInfo) => ({ domain: dynamicInfo.domain, placeholder: attrs.placeholder || options.placeholder }),
});
