/** @odoo-module **/
// "Animals | Farms" at the top of both lists (plan sitemap: users with both).
import { Component } from "@odoo/owl";
import { Segmented } from "../../components/components";
import { router } from "../../core/router";

export class CareSwitch extends Component {
    static template = "kach_vet.CareSwitch";
    static components = { Segmented };
    static props = { value: String };
    options = [{ id: "animals", label: "Animals" }, { id: "farms", label: "Farms" }];
    pick(id) {
        if (id !== this.props.value) router.go("/" + id, { replace: true });
    }
}
