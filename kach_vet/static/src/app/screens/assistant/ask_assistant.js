/** @odoo-module **/
import { Component, useState } from "@odoo/owl";
import { KachVetIcon } from "../../../shared/kach_vet_icons";
import { router } from "../../core/router";
import { session } from "../../core/state";

/** "Ask KachCare Assistant": shown wherever the assistant is open to this visitor. */
export class AskAssistant extends Component {
    static template = "kach_vet.AskAssistant";
    static components = { KachVetIcon };
    static props = { from: { type: Object, optional: true } }; // { q }, { product } or { article }
    static defaultProps = { from: {} };
    setup() {
        this.session = useState(session);
    }
    get open() {
        return this.session.user ? this.session.user.assistant : this.session.config.assistant;
    }
    ask() {
        const path = "/assistant?" + new URLSearchParams(this.props.from);
        router.go(session.user ? path : "/signin?next=" + encodeURIComponent(path));
    }
}
