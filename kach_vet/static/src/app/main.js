/** @odoo-module **/
// Entry point of the KachCare web app.
import { Component, mount, useEffect, useState, whenReady } from "@odoo/owl";
import { templates } from "@web/core/assets";
import { _t, translatedTerms, translationLoaded } from "@web/core/l10n/translation";
import { AppShell } from "./components/app_shell";
import { EmptyState, ToastHost } from "./components/components";
import { analytics } from "./core/analytics";
import { setSignedOutHandler } from "./core/api";
import { outbox, startSync } from "./core/outbox";
import { router } from "./core/router";
import { session, theme } from "./core/state";
import "./screens/auth/auth";
import "./screens/pages";
import "./screens/reminders/reminders";
import "./screens/products/products";
import "./screens/learn/learn";
import "./screens/vet/vet";
import "./screens/shop/shop";
import "./screens/appointments/appointments";
import "./screens/pro/pro";
import { CallRing } from "./screens/call/call";
import { ConsentSheet } from "./screens/account/account";
import { forgetHome } from "./screens/home/home";
import "./screens/sync/sync";

class KachVetApp extends Component {
    static template = "kach_vet.App";
    static components = { AppShell, CallRing, ConsentSheet, EmptyState, ToastHost };
    static props = {};
    setup() {
        this.router = useState(router);
        this.session = useState(session);
        const queue = useState(outbox);
        useEffect((userId) => {
            if (userId) startSync(userId);
        }, () => [this.session.user?.id]);
        // reload the screen once queued changes have arrived, but never under a form being filled in
        useEffect((sent) => {
            if (sent && !/\/(new|edit)$|^\/(vet|pro|call)/.test(router.current.path)) this.router.reloads += 1;
        }, () => [queue.sent]);
    }
    /** A new key per path restarts the entry animation and resets screen state. */
    get screenKey() {
        return this.router.current.path + "#" + this.router.reloads;
    }
}

router.guard = (next) => {
    const route = next.route;
    if (!route) return null;
    if (session.user && route.guest) return "/";
    if (!session.user && !route.public) {
        return next.path === "/" ? "/welcome" : "/signin?next=" + encodeURIComponent(next.path + window.location.search);
    }
    return null;
};

setSignedOutHandler(() => {
    if (session.user) {
        session.user = null;
        forgetHome();
        router.go("/signin?next=" + encodeURIComponent(router.current.path), { replace: true });
    }
});

// No translations are loaded yet (English only), so terms print as written. Without this
// flag Odoo's _t stays lazy and throws while templates compile.
translatedTerms[translationLoaded] = true;

whenReady(async () => {
    theme.apply();
    analytics.start();
    router.onScreen = (pattern) => analytics.screen(pattern);
    router.start();
    document.getElementById("kach_vet_boot")?.remove();
    await mount(KachVetApp, document.body, { templates, dev: !!odoo.debug, translateFn: _t, name: "KachCare" });
    session.loadConfig();
    if ("serviceWorker" in navigator) {
        navigator.serviceWorker.register("/app/sw.js", { scope: "/app" }).catch(() => {});
    }
});
