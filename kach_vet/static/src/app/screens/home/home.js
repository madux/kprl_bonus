/** @odoo-module **/
// Home (plan S5): one call, cached on the device, sections hide when they have nothing.
import { Component, onMounted, onWillUnmount, useState } from "@odoo/owl";
import { KachVetIcon } from "../../../shared/kach_vet_icons";
import { Button, ErrorState, Sheet, Skeleton } from "../../components/components";
import { api } from "../../core/api";
import { router, registerRoute } from "../../core/router";
import { session, toasts } from "../../core/state";
import { day, today, uuid } from "../animals/animals";
import { articlePath } from "../learn/learn";
import { ProductCard } from "../products/products";
import { VetLine, casePath, when } from "../vet/vet";

const CACHE_KEY = "kach_vet_home";
const PULL = 70;
const ICONS = { vaccination: "shield", deworming: "repeat", medication: "plus", follow_up: "send", appointment: "calendar",
                weighing: "scale", care: "check" };
const STAGES = { brooding: "Brooding", growing: "Growing / rearing", laying: "Laying", broiler: "Broiler finishing",
                 breeding: "Breeding", weaning: "Weaning", fattening: "Fattening", lactation: "Lactation", dry: "Dry period" };

/** The copy kept on this device is removed on sign-out. */
export function forgetHome() {
    localStorage.removeItem(CACHE_KEY);
}

function cached() {
    try {
        const saved = JSON.parse(localStorage.getItem(CACHE_KEY));
        return saved && saved.user === session.user?.id ? saved : null;
    } catch {
        return null;
    }
}

/** "Overdue 2 days", "Today", "Tomorrow", "Fri 25 Dec". */
function dueLabel(iso) {
    const days = Math.round((new Date(iso + "T00:00:00") - new Date(today() + "T00:00:00")) / 86400000);
    if (days < 0) return days === -1 ? "Overdue 1 day" : `Overdue ${-days} days`;
    if (days < 2) return days ? "Tomorrow" : "Today";
    return new Date(iso + "T00:00:00").toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short" }).replace(",", "");
}

class Home extends Component {
    static template = "kach_vet.Home";
    static components = { KachVetIcon, Button, ErrorState, Sheet, Skeleton, ProductCard, VetLine };
    static props = ["*"];
    setup() {
        this.session = useState(session);
        this.dueLabel = dueLabel;
        this.when = when;
        this.articlePath = articlePath;
        this.day = day;
        const saved = cached();
        this.state = useState({ data: saved?.data || null, at: saved?.at || null, stale: false, error: null,
                                pull: 0, refreshing: false, history: null, done: null });
        if (!session.config.species.length) session.loadConfig();
        this.load();
        // pull down from the top of the page to refresh (touch screens)
        const start = (ev) => (this.from = window.scrollY <= 0 ? ev.touches[0].clientY : null);
        const move = (ev) => {
            if (this.from !== null && this.from !== undefined) {
                this.state.pull = Math.max(0, Math.min(PULL * 1.4, (ev.touches[0].clientY - this.from) / 2));
            }
        };
        const end = () => {
            this.from = null;
            if (this.state.pull >= PULL) this.load();
            this.state.pull = 0;
        };
        onMounted(() => {
            window.addEventListener("touchstart", start, { passive: true });
            window.addEventListener("touchmove", move, { passive: true });
            window.addEventListener("touchend", end);
        });
        onWillUnmount(() => {
            window.removeEventListener("touchstart", start);
            window.removeEventListener("touchmove", move);
            window.removeEventListener("touchend", end);
        });
    }
    async load() {
        this.state.refreshing = true;
        this.state.error = null;
        try {
            const data = await api.get("/home");
            const at = Date.now();
            Object.assign(this.state, { data, at, stale: false });
            localStorage.setItem(CACHE_KEY, JSON.stringify({ user: session.user.id, at, data }));
        } catch (error) {
            if (this.state.data) this.state.stale = true;
            else this.state.error = error;
        }
        this.state.refreshing = false;
    }
    get shownAt() {
        return when(new Date(this.state.at).toISOString());
    }
    get greeting() {
        const hour = Number(new Intl.DateTimeFormat("en-GB", { hour: "2-digit", hourCycle: "h23", timeZone: "Africa/Lagos" }).format(new Date()));
        const part = hour >= 5 && hour < 12 ? "morning" : hour >= 12 && hour < 17 ? "afternoon" : "evening";
        return `Good ${part}, ${this.session.user?.first_name || ""}`;
    }
    get dateLine() {
        return new Date().toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: "Africa/Lagos" });
    }
    /** Farmers log the day; everyone else adds an animal. */
    get actions() {
        const data = this.state.data;
        const unlogged = data.units.filter((u) => u.can_log && !u.logged_today);
        const first = data.units.length
            ? { icon: "edit", label: "Log today’s records", path: unlogged.length === 1 ? this.logPath(unlogged[0]) : "/farms" }
            : { icon: "target", label: "Add animal", path: "/animals/new" };
        return [first, { icon: "send", label: "Ask a vet", path: "/vet/new" }, { icon: "search", label: "Find a product", path: "/products" },
                { icon: "clock", label: "Add reminder", path: "/reminders/new" }];
    }
    get showUnits() {
        return this.state.data.units.length > 0 || this.session.user?.has_farm;
    }
    get showPets() {
        return this.state.data.pets.length > 0 || this.session.user?.keeps_pets;
    }
    get hasNumbers() {
        const config = this.session.config;
        return config.support_phone || config.support_whatsapp;
    }
    icon(item) {
        return ICONS[item.type] || "clock";
    }
    title(item) {
        return item.subject && !item.name.includes(item.subject) ? `${item.name} · ${item.subject}` : item.name;
    }
    stage(unit) {
        return STAGES[unit.production_stage];
    }
    logPath(unit) {
        return `/units/${unit.id}/records/new`;
    }
    go(path) {
        router.go(path);
    }
    openCase(card) {
        router.go(casePath(card));
    }
    done(item) {
        if (item.can_save_history) this.state.history = item;
        else this.complete(item);
    }
    async complete(item, body = {}) {
        this.state.history = null;
        if (this.state.done) return;
        this.state.done = item.id;
        try {
            const result = await api.post(`/reminders/${item.id}/done`, body, uuid());
            toasts.show(result.queued ? "Saved on this phone. It will sync when you reconnect." : result.next_date ? `Done. Next: ${day(result.next_date)}` : "Done", { type: "success" });
            await new Promise((resolve) => setTimeout(resolve, 300)); // let the tick draw
            await this.load();
        } catch (error) {
            toasts.show(error.message, { type: "error" });
        }
        this.state.done = null;
    }
}

registerRoute("/", { component: Home, tab: "home", title: "Home" });
