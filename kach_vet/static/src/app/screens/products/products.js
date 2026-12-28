/** @odoo-module **/
// Product Centre (plan S17, S18). Public pages; saving and recording need an account.
import { Component, onWillUnmount, useEffect, useRef, useState } from "@odoo/owl";
import { KachVetIcon } from "../../../shared/kach_vet_icons";
import { Button, EmptyState, ErrorState, Sheet, Skeleton } from "../../components/components";
import { api } from "../../core/api";
import { showPassage } from "../../core/motion";
import { router, registerRoute } from "../../core/router";
import { session, toasts } from "../../core/state";
import { RecordSheet, day } from "../animals/animals";
import { AskAssistant } from "../assistant/ask_assistant";
import { BuyBox, naira } from "../shop/shop";

const PARTS = { KachVetIcon, Button, EmptyState, ErrorState, Sheet, Skeleton };
const CATEGORY_ICONS = { antibiotic: "shield", antiparasitic: "target", vitamin: "sparkles", supplement: "layers",
                         vaccine: "syringe", feed: "piggy", disinfectant: "drop", other: "grid" };
const RECORD_TYPE = { vaccine: "vaccination", antiparasitic: "deworming" };
const SEARCH_DELAY = 400;

export const slug = (name) => name.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
export const productPath = (p) => `/products/${p.id}-${slug(p.name)}`;
const signIn = () => router.go("/signin?next=" + encodeURIComponent(router.current.path));

export class ProductCard extends Component {
    static template = "kach_vet.ProductCard";
    static components = { KachVetIcon };
    static props = { product: Object };
    open() {
        router.go(productPath(this.props.product));
    }
}

class ProductList extends Component {
    static template = "kach_vet.ProductList";
    static components = { ...PARTS, ProductCard, AskAssistant };
    static props = ["*"];
    setup() {
        this.session = useState(session);
        const route = router.current;
        this.category = route.params.category || "";
        this.icons = CATEGORY_ICONS;
        const mine = session.user?.species_ids?.[0] || 0;
        this.state = useState({
            q: route.query.q || "", species: route.query.species !== undefined ? Number(route.query.species) : mine,
            form: "", sort: "", loading: true, error: null, items: [], cursor: null, categories: [], forms: [], popular: [],
        });
        this.timer = null;
        onWillUnmount(() => clearTimeout(this.timer));
        this.start();
    }
    async start() {
        if (!session.config.species.length) await session.loadConfig();
        await this.load();
    }
    /** The home view shows categories and what is popular; anything narrower is a list. */
    get browsing() {
        return !this.category && !this.state.q.trim();
    }
    query(cursor) {
        const params = new URLSearchParams();
        const s = this.state;
        if (s.q.trim()) params.set("q", s.q.trim());
        if (s.species) params.set("species", s.species);
        if (this.category) params.set("category", this.category);
        if (s.form) params.set("form", s.form);
        if (this.browsing) params.set("sort", "viewed");
        else if (s.sort) params.set("sort", s.sort);
        if (cursor) params.set("cursor", cursor);
        return "/products?" + params;
    }
    async load() {
        this.state.error = null;
        const asked = this.query();
        try {
            const data = await api.get(asked);
            if (asked !== this.query()) return; // typed or filtered again meanwhile
            Object.assign(this.state, { items: data.items, cursor: data.next_cursor, categories: data.categories, forms: data.forms, loading: false });
        } catch (error) {
            this.state.error = error;
        }
    }
    async more() {
        const data = await api.get(this.query(this.state.cursor));
        this.state.items = this.state.items.concat(data.items);
        this.state.cursor = data.next_cursor;
    }
    search(value) {
        this.state.q = value;
        clearTimeout(this.timer);
        this.timer = setTimeout(() => this.load(), SEARCH_DELAY);
    }
    pick(key, value) {
        this.state[key] = value;
        this.load();
    }
    get speciesName() {
        return this.session.config.species.find((s) => s.id === this.state.species)?.name.toLowerCase();
    }
    get categoryName() {
        return this.state.categories.find((c) => c.id === this.category)?.label || "";
    }
    openCategory(id) {
        router.go(`/products/c/${id}${this.state.species ? "?species=" + this.state.species : ""}`);
    }
    go(path) {
        router.go(path);
    }
}

class ProductDetail extends Component {
    static template = "kach_vet.ProductDetail";
    static components = { ...PARTS, ProductCard, RecordSheet, BuyBox, AskAssistant };
    static props = ["*"];
    setup() {
        this.session = useState(session);
        this.id = parseInt(router.current.params.slug, 10) || 0;
        const { s: section, find } = router.current.query; // from a source of the assistant
        this.day = day;
        this.state = useState({ product: null, error: null, photo: 0, zoom: false, open: { use: true, [section]: true }, sheet: null,
                                subjects: null, subject: null, where: null, pop: false });
        const page = useRef("page");
        useEffect((ready) => {
            if (!ready || !find) return;
            const part = page.el.querySelector(`[data-section="${CSS.escape(section || "")}"]`);
            showPassage(part, find, part);
        }, () => [!!this.state.product]);
        this.load();
    }
    async load() {
        this.state.error = null;
        try {
            if (!session.config.species.length) await session.loadConfig();
            this.state.product = await api.get(`/products/${this.id}`);
            document.title = `${this.state.product.name} · KachCare`;
        } catch (error) {
            this.state.error = error;
        }
    }
    get sections() {
        const p = this.state.product;
        return [["use", "What it’s used for", p.indications], ["composition", "Composition", p.ingredients],
                ["dosage", "Dosage and how to give it", p.dosage || p.doses.length],
                ["precautions", "Precautions and when not to use", p.precautions || p.contraindications],
                ["storage", "Storage", p.storage], ["packs", "Pack sizes", p.pack_sizes], ["faqs", "Questions", p.faqs.length]]
            .filter((s) => s[2]).map(([id, label]) => ({ id, label }));
    }
    get withdrawal() {
        const p = this.state.product;
        return [["Meat", p.withdrawal_meat_days], ["Eggs", p.withdrawal_egg_days], ["Milk", p.withdrawal_milk_days]]
            .map(([label, days]) => ({ label, text: days ? `${days} day${days === 1 ? "" : "s"}` : "Check label" }));
    }
    toggle(id) {
        this.state.open[id] = !this.state.open[id];
    }
    swipe(ev) {
        const width = ev.target.clientWidth;
        if (width) this.state.photo = Math.round(ev.target.scrollLeft / width);
    }
    async toggleSaved() {
        if (!session.user) return signIn();
        const product = this.state.product;
        try {
            const data = product.saved ? await api.delete("/me/saved", { product_id: product.id })
                : await api.post("/me/saved", { product_id: product.id });
            product.saved = data.saved;
            this.state.pop = data.saved;
            toasts.show(data.saved ? "Saved" : "Removed from saved", { type: "success" });
        } catch (error) {
            toasts.show(error.message, { type: "error" });
        }
    }
    async share() {
        const p = this.state.product;
        const url = window.location.origin + "/app" + productPath(p);
        try {
            if (navigator.share) await navigator.share({ title: p.name, url });
            else window.open("https://wa.me/?text=" + encodeURIComponent(`${p.name} ${url}`), "_blank", "noopener");
        } catch {
            // the share sheet was closed
        }
    }
    async recordUse() {
        if (!session.user) return signIn();
        const data = await api.get("/reminders/subjects");
        const fits = (row) => this.state.product.species_ids.includes(row.species_id);
        this.state.subjects = [...data.animals.filter(fits).map((a) => ({ ...a, path: "/animals/" + a.id, unit: false })),
                               ...data.units.filter(fits).map((u) => ({ ...u, path: "/units/" + u.id, unit: true }))];
        this.state.sheet = "pick";
    }
    choose(subject) {
        this.state.subject = subject;
        this.state.sheet = "record";
    }
    get preset() {
        return { type: RECORD_TYPE[this.state.product.category] || "medication", product_id: this.state.product.id };
    }
    recorded() {
        this.state.sheet = null;
    }
    async whereToBuy(state) {
        this.state.where = await api.get("/distributors" + (state ? "?state=" + state : ""));
        this.state.sheet = "where";
    }
    ask() {
        router.go("/vet/new?product=" + this.id);
    }
    go(path) {
        router.go(path);
    }
}

registerRoute("/products", { component: ProductList, public: true, tab: "products", title: "Products" });
registerRoute("/products/c/:category", { component: ProductList, public: true, tab: "products", title: "Products", back: "/products" });
registerRoute("/products/:slug", { component: ProductDetail, public: true, tab: "products", title: "Product", back: "/products" });
