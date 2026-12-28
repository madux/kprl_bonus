/** @odoo-module **/
// Small shared stores: the signed-in user, public config, toasts, connection and theme.
import { reactive } from "@odoo/owl";
import { session as odooSession } from "@web/session";
import { api } from "./api";

const USER_KEY = "kach_vet_user";
const boot = odooSession.kach_vet || {};
// the offline page names nobody, so the person last signed in on this device is used
if (boot.user) localStorage.setItem(USER_KEY, JSON.stringify(boot.user));
const remembered = boot.offline_shell && JSON.parse(localStorage.getItem(USER_KEY) || "null");

export const session = reactive({
    user: boot.user || remembered || null,
    config: { species: [] },
    set(payload) {
        this.user = payload.user;
        if (payload.user) localStorage.setItem(USER_KEY, JSON.stringify(payload.user));
        if (payload.deletion_cancelled) toasts.show("Welcome back. Your account will not be deleted.", { type: "success", time: 8000 });
    },
    async loadConfig() {
        try {
            this.config = await api.get("/config");
        } catch {
            // the app works with defaults; screens that need config show their own error state
        }
    },
});

let toastId = 0;
export const toasts = reactive({
    items: [],
    show(message, { type = "neutral", action = null, actionLabel = "", time = 4000 } = {}) {
        const id = ++toastId;
        this.items = [{ id, message, type, action, actionLabel }]; // one at a time
        setTimeout(() => this.dismiss(id), time);
    },
    dismiss(id) {
        this.items = this.items.filter((t) => t.id !== id);
    },
});

export const network = reactive({ online: navigator.onLine });
window.addEventListener("online", () => (network.online = true));
window.addEventListener("offline", () => (network.online = false));

const THEME_KEY = "kach_vet_theme";
export const theme = reactive({
    value: localStorage.getItem(THEME_KEY) || "dark", // dark unless the person chooses otherwise
    set(value) {
        this.value = value;
        localStorage.setItem(THEME_KEY, value);
        this.apply();
    },
    apply() {
        document.documentElement.dataset.kach_vetTheme = this.value;
    },
});
