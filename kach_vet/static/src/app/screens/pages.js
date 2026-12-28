/** @odoo-module **/
// Small pages that belong to no feature folder.
import { Component, useState } from "@odoo/owl";
import { Button, EmptyState, Spinner } from "../components/components";
import { api } from "../core/api";
import { router, registerRoute } from "../core/router";
import { session } from "../core/state";

/** The emailed link lands here. Confirming takes a tap, so mail scanners that open links change nothing. */
class VerifyEmail extends Component {
    static template = "kach_vet.VerifyEmail";
    static components = { Button, EmptyState, Spinner };
    static props = ["*"];
    setup() {
        this.state = useState({ busy: false, done: false, problem: "" });
    }
    async confirm() {
        this.state.busy = true;
        this.state.problem = "";
        try {
            const data = await api.post("/email/verify", { token: router.current.query.token || "" });
            if (session.user && session.user.email === data.email) session.user.email_verified = true;
            this.state.done = true;
        } catch (error) {
            this.state.problem = error.message;
        }
        this.state.busy = false;
    }
    home() {
        router.go("/", { replace: true });
    }
}

registerRoute("/verify-email", { component: VerifyEmail, public: true, shell: false });
