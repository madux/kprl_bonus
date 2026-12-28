/** @odoo-module **/
// Navigation around every signed-in screen: tabs on phones, rail on tablets, sidebar on desktop.
import { Component, onMounted, onWillUnmount, useEffect, useRef, useState } from "@odoo/owl";
import { KachVetIcon } from "../../shared/kach_vet_icons";
import { inbox } from "../core/live";
import { cartState } from "../screens/shop/shop";
import { shake } from "../core/motion";
import { router } from "../core/router";
import { session } from "../core/state";

const RAIL_KEY = "kach_vet_rail";

export class AppShell extends Component {
    static template = "kach_vet.AppShell";
    static components = { KachVetIcon };
    static props = { slots: Object };
    setup() {
        this.router = useState(router);
        this.session = useState(session);
        this.state = useState({ hidden: false, rail: localStorage.getItem(RAIL_KEY) === "1" });
        this.inbox = useState(inbox);
        this.cart = useState(cartState);
        onMounted(() => cartState.refresh());
        const bell = useRef("bell");
        let seen = 0;
        useEffect((count) => {
            if (count > seen) shake(bell.el); // once, when something new arrives
            seen = count;
        }, () => [this.inbox.unread]);
        onMounted(() => this.session.user && inbox.start());
        onWillUnmount(() => inbox.stop());
        let last = 0;
        const onScroll = () => {
            const y = window.scrollY;
            if (Math.abs(y - last) > 8) {
                this.state.hidden = y > last && y > 80;
                last = y;
            }
        };
        onMounted(() => window.addEventListener("scroll", onScroll, { passive: true }));
        onWillUnmount(() => window.removeEventListener("scroll", onScroll));
    }
    get tabs() {
        const user = this.session.user || {};
        const farmer = user.account_type === "farmer" && !user.keeps_pets;
        return [
            { id: "home", path: "/", label: "Home", icon: "home" },
            farmer ? { id: "care", path: "/farms", label: "My Farm", icon: "building" }
                : { id: "care", path: "/animals", label: "My Animals", icon: "target" },
            { id: "products", path: "/products", label: "Products", icon: "shield" },
            { id: "learn", path: "/learn", label: "Learn", icon: "file" },
            { id: "vet", path: "/vet", label: "Ask a Vet", icon: "send" },
        ];
    }
    get activeTab() {
        const route = this.router.current.route;
        return route ? route.tab : "";
    }
    get activeIndex() {
        return this.tabs.findIndex((t) => t.id === this.activeTab);
    }
    get initials() {
        const parts = ((this.session.user && this.session.user.name) || "").split(" ").filter(Boolean);
        return parts.map((p) => p[0]).slice(0, 2).join("").toUpperCase();
    }
    go(path) {
        router.go(path);
    }
    toggleRail() {
        this.state.rail = !this.state.rail;
        localStorage.setItem(RAIL_KEY, this.state.rail ? "1" : "0");
    }
}
