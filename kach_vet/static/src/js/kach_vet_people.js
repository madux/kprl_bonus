/** @odoo-module **/
/* People picker, as in the design: a field that shows the chosen person (avatar, name,
 * role · level, "Change") and opens a dialog listing employees grouped by department,
 * two per row, with a search box, a department filter and "N selected · Confirm".
 *
 *   <field name="employee_id" widget="kach_vet_people"/>
 *   <field name="employee_ids" widget="kach_vet_people" options="{'title': 'Select employees'}"/>
 * Works for many2one and many2many fields to hr.employee; the field's domain applies.
 */
import { Component, markup, onWillStart, onWillUpdateProps, toRaw, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { Dialog } from "@web/core/dialog/dialog";
import { useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { Domain } from "@web/core/domain";
import { avatarHtml } from "./kach_vet_core";
import { KachVetIcon } from "./kach_vet_core";

const SHOW_MAX = 160;

export class KachVetPeopleDialog extends Component {
    static template = "kach_vet.KachVetPeopleDialog";
    static components = { Dialog, KachVetIcon };
    static props = ["close", "title", "sub?", "multi?", "selected?", "domain?", "confirmLabel?", "onConfirm"];

    setup() {
        this.orm = useService("orm");
        const plain = (rows) => (rows || []).map((r) => ({ ...toRaw(r) }));
        this.state = useState({ q: "", dept: "", rows: [], total: 0, depts: [], sel: plain(this.props.selected), loading: true });
        this._timer = null;
        onWillStart(async () => {
            this.state.depts = await this.orm.searchRead("hr.department", [], ["name"], { order: "name" });
            await this.load();
        });
    }
    async load() {
        const q = this.state.q.trim();
        const parts = [this.props.domain || []];
        if (q) {
            parts.push(["|", "|", "|", "|", ["name", "ilike", q], ["job_title", "ilike", q],
                ["department_id.name", "ilike", q], ["work_location_id.name", "ilike", q], ["barcode", "ilike", q]]);
        }
        if (this.state.dept) {
            parts.push([["department_id", "=", parseInt(this.state.dept, 10)]]);
        }
        try {
            const res = await this.orm.call("hr.employee", "kach_vet_picker_data", [Domain.and(parts).toList()], { limit: SHOW_MAX });
            this.state.rows = res.rows || [];
            this.state.total = res.total || 0;
        } finally {
            this.state.loading = false;
        }
    }
    onSearch(ev) {
        this.state.q = ev.target.value;
        clearTimeout(this._timer);
        this._timer = setTimeout(() => this.load(), 250);
    }
    onDept(ev) {
        this.state.dept = ev.target.value;
        this.load();
    }
    get groups() {
        const map = new Map();
        for (const r of this.state.rows) {
            if (!map.has(r.dept)) map.set(r.dept, []);
            map.get(r.dept).push(r);
        }
        return [...map.entries()].map(([name, rows]) => ({ name, rows }));
    }
    avatar(name) {
        return markup(avatarHtml(name));
    }
    isOn(row) {
        return this.state.sel.some((s) => s.id === row.id);
    }
    toggle(row) {
        if (row.reason) return;
        if (this.props.multi) {
            this.state.sel = this.isOn(row) ? this.state.sel.filter((s) => s.id !== row.id) : [...this.state.sel, row];
        } else {
            this.state.sel = [row];
        }
    }
    clear() {
        this.state.sel = [];
    }
    confirm() {
        const rows = toRaw(this.state.sel).map((r) => ({ ...toRaw(r) }));
        this.props.close();
        this.props.onConfirm(rows);
    }
}

export class KachVetPeopleField extends Component {
    static template = "kach_vet.KachVetPeopleField";
    static components = { KachVetIcon };
    static props = {
        ...standardFieldProps,
        title: { type: String, optional: true },
        confirmLabel: { type: String, optional: true },
        domain: { type: [Array, Function], optional: true },
    };

    setup() {
        this.orm = useService("orm");
        this.dialog = useService("dialog");
        this.info = useState({ rows: [] });
        onWillStart(() => this.fetch(this.props));
        onWillUpdateProps((next) => {
            if (JSON.stringify(this.ids(next)) !== JSON.stringify(this.ids(this.props))) {
                return this.fetch(next);
            }
        });
    }
    get multi() {
        return this.props.record.fields[this.props.name].type === "many2many";
    }
    ids(props) {
        const value = props.record.data[props.name];
        if (props.record.fields[props.name].type === "many2many") {
            return value ? [...value.currentIds] : [];
        }
        return value ? [value[0]] : [];
    }
    async fetch(props) {
        const ids = this.ids(props).filter((id) => typeof id === "number");
        if (!ids.length) {
            this.info.rows = [];
            return;
        }
        try {
            const res = await this.orm.call("hr.employee", "kach_vet_picker_data", [[["id", "in", ids]]], { limit: ids.length });
            const byId = Object.fromEntries((res.rows || []).map((r) => [r.id, r]));
            this.info.rows = ids.map((id) => byId[id]).filter(Boolean);
        } catch {
            this.info.rows = [];
        }
    }
    avatar(name, size) {
        return markup(avatarHtml(name, size || ""));
    }
    get domain() {
        try {
            const d = typeof this.props.domain === "function" ? this.props.domain() : this.props.domain;
            return Array.isArray(d) ? d : [];
        } catch {
            return [];
        }
    }
    open() {
        if (this.props.readonly) return;
        this.dialog.add(KachVetPeopleDialog, {
            title: this.props.title || (this.multi ? _t("Select employees") : _t("Select employee")),
            sub: _t("Search by name, department, level or role"),
            multi: this.multi,
            selected: this.info.rows,
            domain: this.domain,
            confirmLabel: this.props.confirmLabel || _t("Confirm"),
            onConfirm: (rows) => this.apply(rows),
        });
    }
    async apply(rows) {
        const name = this.props.name;
        if (this.multi) {
            const list = this.props.record.data[name];
            const now = new Set(list.currentIds);
            const want = new Set(rows.map((r) => r.id));
            await list.addAndRemove({
                add: [...want].filter((id) => !now.has(id)),
                remove: [...now].filter((id) => !want.has(id)),
            });
        } else {
            const row = rows[0];
            await this.props.record.update({ [name]: row ? [row.id, row.name] : false });
        }
        this.info.rows = rows.map((r) => ({ ...r }));
    }
    async remove(row) {
        if (this.props.readonly) return;
        const name = this.props.name;
        if (this.multi) {
            await this.props.record.data[name].addAndRemove({ remove: [row.id] });
        } else {
            await this.props.record.update({ [name]: false });
        }
        this.info.rows = this.info.rows.filter((r) => r.id !== row.id);
    }
}

registry.category("fields").add("kach_vet_people", {
    component: KachVetPeopleField,
    displayName: _t("People picker"),
    supportedTypes: ["many2one", "many2many"],
    extractProps: ({ options, string }, dynamicInfo) => ({
        title: options.title || string || undefined,
        confirmLabel: options.confirm || undefined,
        domain: dynamicInfo && dynamicInfo.domain,
    }),
});
