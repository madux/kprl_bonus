/** @odoo-module **/
// history.pushState router for /app/*. Screens register themselves with registerRoute().
import { reactive } from "@odoo/owl";

export const PREFIX = "/app";
const routes = [];

/** pattern like "/animals/:id"; options: { component, public, tab, title, back, shell } */
export function registerRoute(pattern, options) {
    const keys = [];
    const regex = new RegExp("^" + pattern.replace(/:(\w+)/g, (_, k) => (keys.push(k), "([^/]+)")) + "/?$");
    routes.push({ pattern, regex, keys, shell: true, ...options });
}

function match(path) {
    for (const route of routes) {
        const found = path.match(route.regex);
        if (found) {
            const params = Object.fromEntries(route.keys.map((k, i) => [k, decodeURIComponent(found[i + 1])]));
            return { route, params };
        }
    }
    return { route: null, params: {} };
}

function read() {
    const path = window.location.pathname.slice(PREFIX.length) || "/";
    const query = Object.fromEntries(new URLSearchParams(window.location.search));
    return { path, query, ...match(path) };
}

export const router = reactive({
    current: { path: "/", params: {}, query: {}, route: null },
    direction: "forward",
    reloads: 0,
    depth: (window.history.state && window.history.state.depth) || 0,
    guard: null, // (next) => redirect path or null
    onScreen: null, // (pattern) => told about every screen shown
    blocker: null, // (proceed) => true to hold an in-app navigation until proceed() is called

    start() {
        window.addEventListener("popstate", (ev) => {
            const depth = (ev.state && ev.state.depth) || 0;
            this.direction = depth < this.depth ? "back" : "forward";
            this.depth = depth;
            this.apply();
        });
        this.apply();
    },
    apply() {
        let next = read();
        const redirect = this.guard && this.guard(next);
        if (redirect && redirect !== next.path) {
            window.history.replaceState({ depth: this.depth }, "", PREFIX + redirect);
            next = read();
        }
        this.current = next;
        this.onScreen?.(next.route && next.route.pattern);
        window.scrollTo(0, 0);
    },
    go(path, { replace = false } = {}) {
        if (this.blocker && this.blocker(() => this.go(path, { replace }))) return;
        if (!replace) this.depth += 1;
        this.direction = "forward";
        window.history[replace ? "replaceState" : "pushState"]({ depth: this.depth }, "", PREFIX + (path === "/" ? "" : path));
        this.apply();
    },
    back(fallback = "/") {
        if (this.blocker && this.blocker(() => this.back(fallback))) return;
        if (this.depth > 0) window.history.back();
        else this.go(fallback, { replace: true });
    },
});
