/** @odoo-module **/
// Odoo's bus websocket: the bell's unread count (with a slow poll as a fallback) and calls.
import { reactive } from "@odoo/owl";
import { session as odooSession } from "@web/session";
import { api } from "./api";
import { toasts } from "./state";

const POLL_MS = 60000;
let socket = null;
let timer = null;
let retry = null;
let attempts = 0;
let lastId = 0;
let holders = 0;
const listeners = new Map();

/** Runs `handler(payload)` for every bus message of this type, until the returned function is called. */
export function onBus(type, handler) {
    if (!listeners.has(type)) listeners.set(type, new Set());
    listeners.get(type).add(handler);
    return () => listeners.get(type).delete(handler);
}

function connect() {
    if (!holders || !window.WebSocket) return;
    const scheme = window.location.protocol === "https:" ? "wss" : "ws";
    const current = new WebSocket(`${scheme}://${window.location.host}/websocket?version=${odooSession.kach_vet_ws || ""}`);
    socket = current;
    current.addEventListener("open", () => {
        attempts = 0;
        current.send(JSON.stringify({ event_name: "subscribe", data: { channels: [], last: lastId } }));
    });
    current.addEventListener("message", (ev) => {
        for (const item of JSON.parse(ev.data)) {
            lastId = Math.max(lastId, item.id);
            for (const handler of listeners.get(item.message.type) || []) handler(item.message.payload || {});
        }
    });
    current.addEventListener("close", () => {
        if (holders && socket === current) retry = setTimeout(connect, Math.min(60000, 1000 * 2 ** ++attempts));
    });
}

/** Keeps the websocket open until the returned function is called. */
export function holdBus() {
    if (++holders === 1) connect();
    let held = true;
    return () => {
        if (!held) return;
        held = false;
        if (--holders === 0) {
            clearTimeout(retry);
            socket?.close();
            socket = null;
        }
    };
}

export const inbox = reactive({
    unread: 0,
    release: null,
    async refresh() {
        try {
            this.unread = (await api.get("/notifications/unread-count")).count;
        } catch {
            // offline or signed out: the next poll tries again
        }
    },
    start() {
        if (this.release) return;
        this.release = holdBus();
        this.refresh();
        timer = setInterval(() => document.visibilityState === "visible" && this.refresh(), POLL_MS);
    },
    stop() {
        clearInterval(timer);
        this.release?.();
        this.release = null;
        this.unread = 0;
    },
});

onBus("kach_vet.notification", (alert) => {
    inbox.refresh();
    if (alert.toast) toasts.show(alert.title); // only when the customer's settings allow it
});
