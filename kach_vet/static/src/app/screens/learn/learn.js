/** @odoo-module **/
// Knowledge Centre (plan S19, S20) and the Saved list. Public pages.
import { Component, markup, onWillUnmount, useEffect, useRef, useState } from "@odoo/owl";
import { KachVetIcon } from "../../../shared/kach_vet_icons";
import { Button, EmptyState, ErrorState, Sheet, Skeleton } from "../../components/components";
import { api } from "../../core/api";
import { showPassage } from "../../core/motion";
import { offline } from "../../core/offline";
import { router, registerRoute } from "../../core/router";
import { network, session, toasts } from "../../core/state";
import { day } from "../animals/animals";
import { AskAssistant } from "../assistant/ask_assistant";
import { ProductCard, slug } from "../products/products";

const PARTS = { KachVetIcon, Button, EmptyState, ErrorState, Sheet, Skeleton };
const TYPES = [["article", "Articles"], ["disease", "Disease guides"], ["vaccination", "Vaccination guides"], ["video", "Videos"],
               ["faq", "FAQs"], ["training", "Training"], ["bulletin", "Bulletins"], ["document", "Documents"], ["new", "New this month"]];
const REASONS = [["technical", "Too technical"], ["missing", "Missing information"], ["not_mine", "Not for my animal"], ["other", "Other"]];
const TEXT_KEY = "kach_vet_text_size";
const SEARCH_DELAY = 400;

export const articlePath = (a) => `/learn/a/${a.id}-${slug(a.name)}`;

export class ArticleCard extends Component {
    static template = "kach_vet.ArticleCard";
    static components = { KachVetIcon };
    static props = { article: Object };
    get length() {
        const a = this.props.article;
        return a.type === "video" && a.video_duration ? `${a.video_duration} video` : `${a.reading_minutes} min read`;
    }
    get date() {
        return this.props.article.date ? day(this.props.article.date) : "";
    }
    open() {
        router.go(articlePath(this.props.article));
    }
}

class Learn extends Component {
    static template = "kach_vet.Learn";
    static components = { ...PARTS, ArticleCard, AskAssistant };
    static props = ["*"];
    setup() {
        this.session = useState(session);
        const route = router.current;
        this.listing = route.route.pattern !== "/learn" && route.route.pattern !== "/learn/:species";
        this.topic = Number(route.params.topic) || 0;
        this.code = route.params.species || "";
        this.types = TYPES;
        this.state = useState({
            q: "", type: route.query.type || "", species: Number(route.query.species) || 0, topics: [],
            shelves: [], items: [], cursor: null, loading: true, error: null,
        });
        this.timer = null;
        onWillUnmount(() => clearTimeout(this.timer));
        this.start();
    }
    async start() {
        if (!session.config.species.length) await session.loadConfig();
        // the species in the address, else the reader's own (not on the unfiltered "all" page)
        const own = session.user?.species_ids?.[0] || 0;
        if (this.code) this.state.species = session.config.species.find((s) => s.code === this.code)?.id || 0;
        else if (!this.listing && router.current.query.all === undefined) this.state.species = own;
        api.get("/topics").then((data) => (this.state.topics = data.topics)).catch(() => {});
        await this.load();
    }
    get showList() {
        return this.listing || !!this.state.q.trim();
    }
    query(cursor) {
        const params = new URLSearchParams();
        const s = this.state;
        if (s.species) params.set("species", s.species);
        if (!this.showList) params.set("shelves", "1");
        else {
            if (s.q.trim()) params.set("q", s.q.trim());
            if (s.type) params.set("type", s.type);
            if (this.topic) params.set("topic", this.topic);
        }
        if (cursor) params.set("cursor", cursor);
        return "/articles?" + params;
    }
    async load() {
        this.state.error = null;
        const asked = this.query();
        try {
            const data = await api.get(asked);
            if (asked !== this.query()) return; // typed or filtered again meanwhile
            Object.assign(this.state, { shelves: data.shelves || [], items: data.items || [], cursor: data.next_cursor || null, loading: false });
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
    pickType(type) {
        this.state.type = type;
        this.load();
    }
    pickSpecies(species) {
        const again = this.state.species === species.id;
        if (this.listing) {
            this.state.species = again ? 0 : species.id;
            this.load();
        } else router.go(again ? "/learn?all=1" : `/learn/${species.code}`);
    }
    get title() {
        if (this.topic) return this.state.topics.find((t) => t.id === this.topic)?.name || "";
        return this.state.q.trim() ? "Results" : "";
    }
    seeAll(shelf) {
        router.go(`/learn/list?type=${shelf}${this.state.species ? "&species=" + this.state.species : ""}`);
    }
    go(path) {
        router.go(path);
    }
}

/** Where a video link can be played inside the page. */
function player(url) {
    const youtube = url.match(/^https?:\/\/(?:www\.)?(?:youtube\.com\/watch\?v=|youtu\.be\/)([\w-]{6,})/);
    if (youtube) return { frame: `https://www.youtube-nocookie.com/embed/${youtube[1]}?autoplay=1` };
    const vimeo = url.match(/^https?:\/\/(?:www\.)?vimeo\.com\/(\d+)/);
    if (vimeo) return { frame: `https://player.vimeo.com/video/${vimeo[1]}?autoplay=1` };
    return /^https?:\/\/\S+\.(mp4|webm)(\?\S*)?$/i.test(url) ? { file: url } : null;
}

class Reader extends Component {
    static template = "kach_vet.Reader";
    static components = { ...PARTS, ProductCard, AskAssistant };
    static props = ["*"];
    setup() {
        this.session = useState(session);
        this.network = useState(network);
        this.id = parseInt(router.current.params.slug, 10) || 0;
        this.reasons = REASONS;
        this.day = day;
        const dataSaver = !!navigator.connection?.saveData;
        this.state = useState({ article: null, error: null, progress: 0, size: Number(localStorage.getItem(TEXT_KEY) || 1),
                                cover: !dataSaver, video: null, zoom: false, sheet: null, offline: false, copy: false, updated: null,
                                answer: null, reason: "", comment: "", sent: false });
        this.body = useRef("body");
        const onScroll = () => {
            const room = document.documentElement.scrollHeight - window.innerHeight;
            this.state.progress = room > 0 ? Math.min(1, window.scrollY / room) : 1;
        };
        window.addEventListener("scroll", onScroll, { passive: true });
        onWillUnmount(() => window.removeEventListener("scroll", onScroll));
        // the editor's "danger" banner is the emergency callout: give it the call button
        useEffect((el) => {
            const phone = this.session.config.support_phone;
            if (!el || !phone) return;
            for (const box of el.querySelectorAll(".alert-danger")) {
                if (box.querySelector(".kach_vet_callline")) continue;
                const link = document.createElement("a");
                link.className = "kach_vet_callline";
                link.href = "tel:" + phone;
                link.textContent = "Call vet line";
                box.append(link);
            }
        }, () => [this.body.el, this.session.config.support_phone]);
        const { find } = router.current.query; // from a source of the assistant
        useEffect((el) => showPassage(el, find), () => [this.body.el]);
        useEffect((online) => {
            if (online && this.state.offline) this.checkForUpdate();
        }, () => [this.network.online]);
        this.load();
    }
    async load() {
        this.state.error = null;
        this.state.offline = false;
        const kept = await offline.get(this.id);
        this.state.copy = !!kept;
        try {
            if (!session.config.species.length) await session.loadConfig();
            const article = await api.get(`/articles/${this.id}`);
            this.show(article);
            if (kept) offline.put(article); // keep the saved copy current
        } catch (error) {
            if (error.code === "offline" && kept) {
                this.state.offline = true;
                this.show(kept);
            } else {
                if (error.status === 404 && kept) offline.remove(this.id);
                this.state.error = error;
            }
        }
    }
    show(article) {
        // sanitised by Odoo when the editor saved it. Made once: a new markup() on each render (every
        // scroll step) would rebuild the text and drop the call button and the marked passage
        this.html = markup(article.body);
        this.state.article = article;
        document.title = `${article.name} · KachCare`;
    }
    async checkForUpdate() {
        try {
            const article = await api.get(`/articles/${this.id}`);
            if (article.version !== this.state.article.version) this.state.updated = article;
            this.state.offline = false;
        } catch {
            // still unreachable: keep the saved copy
        }
    }
    reload() {
        this.show(this.state.updated);
        offline.put(this.state.updated);
        this.state.updated = null;
    }
    get meta() {
        const a = this.state.article;
        return [`Reviewed by KPRL Technical Team`, a.date && day(a.date), `${a.reading_minutes} min read`].filter(Boolean).join(" · ");
    }
    zoom(ev) {
        if (ev.target.tagName === "IMG") this.state.zoom = ev.target.src;
    }
    play() {
        const url = this.state.article.video.url;
        const inline = player(url);
        if (inline) this.state.video = inline;
        else if (/^https?:/i.test(url)) window.open(url, "_blank", "noopener");
    }
    resize(step) {
        this.state.size = Math.max(0, Math.min(3, this.state.size + step));
        localStorage.setItem(TEXT_KEY, this.state.size);
    }
    async toggleOffline() {
        this.state.sheet = null;
        const article = this.state.article;
        const keep = !this.state.copy;
        try {
            if (keep) await offline.put({ ...article });
            else await offline.remove(article.id);
            this.state.copy = keep;
            // signed in: the Saved list follows the customer to their other devices
            if (session.user && article.saved !== keep) {
                const call = keep ? api.post : api.delete;
                article.saved = (await call("/me/saved", { article_id: article.id })).saved;
            }
            toasts.show(keep ? "Saved for offline reading" : "Removed from saved", { type: "success" });
        } catch (error) {
            toasts.show(error.message, { type: "error" });
        }
    }
    async share() {
        this.state.sheet = null;
        const a = this.state.article;
        const url = window.location.origin + "/app" + articlePath(a);
        try {
            if (navigator.share) await navigator.share({ title: a.name, url });
            else window.open("https://wa.me/?text=" + encodeURIComponent(`${a.name} ${url}`), "_blank", "noopener");
        } catch {
            // the share sheet was closed
        }
    }
    async send(payload) {
        try {
            await api.post(`/articles/${this.id}/feedback`, payload);
            return true;
        } catch (error) {
            toasts.show(error.message, { type: "error" });
            return false;
        }
    }
    async vote(helpful) {
        this.state.answer = helpful;
        if (helpful) this.state.sent = await this.send({ helpful });
    }
    async explain() {
        this.state.sent = await this.send({ helpful: false, reason: this.state.reason || "other", comment: this.state.comment });
    }
    async report() {
        if (!this.state.comment.trim()) return;
        if (await this.send({ helpful: false, reason: "problem", comment: this.state.comment })) {
            this.state.sheet = null;
            this.state.comment = "";
            toasts.show("Thank you. KPRL will look at it.", { type: "success" });
        }
    }
    ask() {
        router.go("/vet/new?article=" + this.id);
    }
    go(path) {
        router.go(path);
    }
}

class Saved extends Component {
    static template = "kach_vet.Saved";
    static components = { ...PARTS, ArticleCard, ProductCard };
    static props = ["*"];
    setup() {
        this.session = useState(session);
        this.state = useState({ loading: true, products: [], articles: [], offline: false, error: null });
        this.load();
    }
    async load() {
        this.state.error = null;
        const kept = await offline.list();
        try {
            if (session.user) {
                const [products, articles] = await Promise.all([api.get("/products?saved=1&limit=50"), api.get("/articles?saved=1&limit=50")]);
                const ids = new Set(articles.items.map((a) => a.id));
                this.state.products = products.items;
                this.state.articles = articles.items.concat(kept.filter((a) => !ids.has(a.id)));
            } else this.state.articles = kept;
        } catch (error) {
            if (error.code !== "offline") this.state.error = error;
            this.state.offline = true;
            this.state.articles = kept;
        }
        this.state.loading = false;
    }
    go(path) {
        router.go(path);
    }
}

registerRoute("/learn", { component: Learn, public: true, tab: "learn", title: "Learn" });
registerRoute("/learn/list", { component: Learn, public: true, tab: "learn", title: "Learn", back: "/learn" });
registerRoute("/learn/topic/:topic", { component: Learn, public: true, tab: "learn", title: "Learn", back: "/learn" });
registerRoute("/learn/a/:slug", { component: Reader, public: true, tab: "learn", title: "Learn", back: "/learn" });
registerRoute("/learn/:species", { component: Learn, public: true, tab: "learn", title: "Learn", back: "/learn" });
// public so saved articles open without a connection
registerRoute("/saved", { component: Saved, public: true, title: "Saved", back: "/" });
