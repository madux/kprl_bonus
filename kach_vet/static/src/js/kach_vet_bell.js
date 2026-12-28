/** @odoo-module **/
// KachCare alerts in Odoo's top bar. The rows are Odoo's own inbox notifications.
import { Component, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { Dropdown } from "@web/core/dropdown/dropdown";
import { DropdownItem } from "@web/core/dropdown/dropdown_item";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { deserializeDateTime } from "@web/core/l10n/dates";

export class KachVetBell extends Component {
    static template = "kach_vet.Bell";
    static components = { Dropdown, DropdownItem };
    static props = {};
    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({ show: false, count: 0, items: [] });
        const bus = this.env.services.bus_service; // useService() cannot wrap this one
        const refresh = () => this.load();
        bus.subscribe("kach_vet.notification", refresh);
        bus.start();
        onWillStart(refresh);
        const timer = setInterval(refresh, 120000); // if the websocket is unavailable
        onWillUnmount(() => clearInterval(timer));
    }
    async load() {
        const data = await this.orm.silent.call("res.users", "kach_vet_bell", []);
        data.items.forEach((item) => (item.when = item.date ? deserializeDateTime(item.date).toRelative() : ""));
        Object.assign(this.state, data);
    }
    async open(item) {
        await this.orm.call("res.users", "kach_vet_bell_read", [[item.id]]);
        this.load();
        if (item.res_model && item.res_id) {
            this.action.doAction({ type: "ir.actions.act_window", res_model: item.res_model, res_id: item.res_id, views: [[false, "form"]] });
        }
    }
    async readAll() {
        await this.orm.call("res.users", "kach_vet_bell_read", []);
        this.load();
    }
}

registry.category("systray").add("kach_vet.bell", {
    Component: KachVetBell,
}, { sequence: 24 });
