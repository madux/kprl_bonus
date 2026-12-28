/** @odoo-module **/
/* List view with the design's quick tabs (with counts) and scope dropdown.
 * Tabs  = search filters named kach_vet_tab_* (in order).
 * Scope = search filters named kach_vet_scope_*.
 * Create button label = action context key kach_vet_create_label. */
import { onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { listView } from "@web/views/list/list_view";
import { ListController } from "@web/views/list/list_controller";
import { kanbanView } from "@web/views/kanban/kanban_view";
import { KanbanController } from "@web/views/kanban/kanban_controller";
import { useService } from "@web/core/utils/hooks";
import { Domain } from "@web/core/domain";
import { KachVetIcon } from "./kach_vet_core";

function kachVetTabsMixin(Base) {
    return class extends Base {
        setup() {
            super.setup();
            this.kachVetOrm = useService("orm");
            this.kachVet = useState({ tabs: [], scopes: [], scopeOpen: false });
            onWillStart(() => this.kachVetLoad());
            this._kachVetOnUpdate = () => this.kachVetLoad();
            this.env.searchModel.addEventListener("update", this._kachVetOnUpdate);
            onWillUnmount(() => this.env.searchModel.removeEventListener("update", this._kachVetOnUpdate));
        }
        /** A button may have moved records to another tab. */
        async afterExecuteActionButton() {
            await super.afterExecuteActionButton(...arguments);
            await this.kachVetLoad();
        }
        get kachVetSubtitle() {
            const ctx = this.props.context || {};
            // only for the list the action was written for (contexts travel to actions opened from buttons)
            return ctx.kach_vet_subtitle && ctx.kach_vet_subtitle_for === this.props.resModel ? ctx.kach_vet_subtitle : "";
        }
        get kachVetCanExport() {
            return !!this.isExportEnable && typeof this.onExportData === "function";
        }
        /** Footer pager like the design: "1 to 10 of 42", rows per page, numbered pages. */
        get kachVetPg() {
            const p = this.env.config.pagerProps;
            if (!p || !p.total || !p.limit) {
                return null;
            }
            const page = Math.floor((p.offset || 0) / p.limit) + 1;
            const pages = Math.max(1, Math.ceil(p.total / p.limit));
            const list = [];
            const add = (n) => list.push({ key: "p" + n, n });
            if (pages <= 7) {
                for (let n = 1; n <= pages; n++) add(n);
            } else {
                add(1);
                if (page > 3) list.push({ key: "g1", gap: true });
                for (let n = Math.max(2, page - 1); n <= Math.min(pages - 1, page + 1); n++) add(n);
                if (page < pages - 2) list.push({ key: "g2", gap: true });
                add(pages);
            }
            return {
                page, pages, list, limit: p.limit, total: p.total,
                from: (p.offset || 0) + 1, to: Math.min(p.total, (p.offset || 0) + p.limit),
                more: !!(this.model.root && this.model.root.hasLimitedCount),
            };
        }
        kachVetGo(page) {
            const p = this.env.config.pagerProps;
            const pages = Math.max(1, Math.ceil(p.total / p.limit));
            if (page < 1 || page > pages) return;
            p.onUpdate({ offset: (page - 1) * p.limit, limit: p.limit });
        }
        kachVetRows(ev) {
            const p = this.env.config.pagerProps;
            p.onUpdate({ offset: 0, limit: parseInt(ev.target.value, 10) || 80 });
        }
        get kachVetCreateLabel() {
            return (this.props.context && this.props.context.kach_vet_create_label) || _t("New");
        }
        _kachVetItems(prefix) {
            return this.env.searchModel
                .getSearchItems((i) => i.type === "filter" && i.name && i.name.startsWith(prefix))
                .sort((a, b) => a.id - b.id);
        }
        _kachVetDomain(item) {
            try {
                return new Domain(item.domain || "[]").toList(this.env.searchModel.domainEvalContext);
            } catch {
                return [];
            }
        }
        async kachVetLoad() {
            const sm = this.env.searchModel;
            const tabs = this._kachVetItems("kach_vet_tab_");
            const scopes = this._kachVetItems("kach_vet_scope_");
            const activeScope = scopes.find((s) => s.isActive);
            const base = Domain.and([sm.globalDomain || [], activeScope ? this._kachVetDomain(activeScope) : []]).toList();
            const out = [];
            if (tabs.length) {
                const ctx = { context: this.props.context };
                const total = await this.kachVetOrm.searchCount(this.props.resModel, base, ctx);
                out.push({ id: "all", label: _t("All"), count: total, active: !tabs.some((t) => t.isActive) });
                const counts = await Promise.all(
                    tabs.map((t) => this.kachVetOrm.searchCount(this.props.resModel, Domain.and([base, this._kachVetDomain(t)]).toList(), ctx))
                );
                tabs.forEach((t, i) => {
                    if (counts[i] || t.isActive || (t.context && t.context.kach_vet_always)) {
                        out.push({ id: t.id, label: t.description, count: counts[i], active: !!t.isActive });
                    }
                });
            }
            this.kachVet.tabs = out;
            this.kachVet.scopes = scopes.map((s) => ({ id: s.id, label: s.description, active: !!s.isActive }));
        }
        get kachVetScopeLabel() {
            const s = this.kachVet.scopes.find((x) => x.active);
            return s ? s.label : (this.kachVet.scopes[0] && this.kachVet.scopes[0].label) || "";
        }
        kachVetSelectTab(tab) {
            const sm = this.env.searchModel;
            for (const t of this._kachVetItems("kach_vet_tab_")) {
                if (t.isActive && t.id !== tab.id) sm.toggleSearchItem(t.id);
            }
            if (tab.id !== "all" && !tab.active) sm.toggleSearchItem(tab.id);
        }
        kachVetSelectScope(scope) {
            const sm = this.env.searchModel;
            this.kachVet.scopeOpen = false;
            for (const s of this._kachVetItems("kach_vet_scope_")) {
                if (s.isActive && s.id !== scope.id) sm.toggleSearchItem(s.id);
            }
            if (!scope.active) sm.toggleSearchItem(scope.id);
        }
    };
}

export class KachVetListController extends kachVetTabsMixin(ListController) {
    static template = "kach_vet.KachVetListView";
    static components = { ...ListController.components, KachVetIcon };
}
registry.category("views").add("kach_vet_list", { ...listView, Controller: KachVetListController });

export class KachVetKanbanController extends kachVetTabsMixin(KanbanController) {
    static template = "kach_vet.KachVetKanbanView";
    static components = { ...KanbanController.components, KachVetIcon };
}
registry.category("views").add("kach_vet_kanban", { ...kanbanView, Controller: KachVetKanbanController });
