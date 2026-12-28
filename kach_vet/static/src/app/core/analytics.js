/** @odoo-module **/
// Screen views, sent in batches. The server drops them unless the person allowed analytics.
import { api } from "./api";
import { session } from "./state";

const BATCH = 10;
const WAIT = 30000;
let queue = [];
let timer = null;
let last = null;

function flush() {
    clearTimeout(timer);
    timer = null;
    const events = queue.splice(0, 50);
    // usage figures are not worth an error message or a retry
    if (events.length && session.user) api.post("/events", { events }).catch(() => {});
}

function add(event) {
    queue.push(event);
    if (queue.length >= BATCH) flush();
    else timer ||= setTimeout(flush, WAIT);
}

export const analytics = {
    /** `pattern` is the route's pattern, so no record id or search text leaves the device. */
    screen(pattern) {
        if (!session.user || !pattern || pattern === last) return;
        if (last === null) add({ type: "app_open" });
        last = pattern;
        add({ type: "screen_view", screen: pattern });
    },
    start() {
        document.addEventListener("visibilitychange", () => document.visibilityState === "hidden" && flush());
    },
};
