/** @odoo-module **/
// KachCare Assistant (plan phase 3). A question is saved in one call and answered in a second one,
// so an emergency shows at once and a lost connection never loses the question.
import { Component, onMounted, onPatched, useRef, useState } from "@odoo/owl";
import { KachVetIcon } from "../../../shared/kach_vet_icons";
import { Button, EmptyState, ErrorState, Sheet, Skeleton } from "../../components/components";
import { api } from "../../core/api";
import { reducedMotion } from "../../core/motion";
import { router, registerRoute } from "../../core/router";
import { session, toasts } from "../../core/state";
import { VetLine, when } from "../vet/vet";

const WORD_MS = 14;
const REVEAL_MS = 1400; // the longest an answer takes to appear
const FEW_LEFT = 5;

class Assistant extends Component {
    static template = "kach_vet.Assistant";
    static components = { KachVetIcon, Button, EmptyState, ErrorState, Sheet, Skeleton, VetLine };
    static props = ["*"];
    setup() {
        this.when = when;
        this.few = FEW_LEFT;
        this.session = useState(session);
        const { params, query } = router.current;
        this.id = Number(params.id) || null;
        this.about = { product_id: Number(query.product) || undefined, article_id: Number(query.article) || undefined };
        this.state = useState({
            loading: true, error: null, chat: null, recent: [], cursor: null, left: null, text: String(query.q || ""),
            sending: null, thinking: false, failed: null, fresh: 0, source: null, toCase: false,
        });
        this.end = useRef("end");
        this.count = 0;
        onMounted(() => this.follow());
        onPatched(() => this.follow());
        this.load();
    }
    get allowed() {
        return !!this.session.user?.assistant;
    }
    async load(more = false) {
        if (!this.allowed) return;
        this.state.error = null;
        try {
            if (!session.config.species.length) await session.loadConfig();
            if (this.id) {
                this.show(await api.get("/assistant/chats/" + this.id));
                if (this.state.chat.waiting) this.answer();
            } else {
                const data = await api.get("/assistant/chats" + (more ? "?cursor=" + this.state.cursor : ""));
                Object.assign(this.state, { recent: more ? this.state.recent.concat(data.items) : data.items, cursor: data.next_cursor, left: data.left });
            }
        } catch (error) {
            this.state.error = error;
        }
        this.state.loading = false;
    }
    show(chat) {
        this.state.chat = chat;
        this.state.left = chat.left;
    }
    /** Keep the newest message in view when there is a new one. */
    follow() {
        const count = (this.state.chat?.messages.length || 0) + (this.state.sending ? 1 : 0) + (this.state.thinking || this.state.failed ? 1 : 0);
        if (count > this.count && this.count && this.end.el) {
            this.end.el.scrollIntoView({ block: "nearest", behavior: reducedMotion() ? "auto" : "smooth" });
        }
        this.count = count;
    }
    keydown(ev) {
        if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) this.submit(ev);
    }
    async submit(ev) {
        ev.preventDefault();
        const text = this.state.text.trim();
        if (text.length < 2 || this.state.sending || this.state.thinking || this.state.failed) return;
        Object.assign(this.state, { sending: text, text: "" });
        try {
            if (!this.id) {
                const chat = await api.post("/assistant/chats", { text, ...this.about });
                return router.go("/assistant/" + chat.id, { replace: true });
            }
            this.show(await api.post(`/assistant/chats/${this.id}/messages`, { text }));
            this.state.sending = null;
            this.answer();
        } catch (error) {
            Object.assign(this.state, { sending: null, text }); // nothing typed is lost
            if (error.code === "daily_limit") this.state.left = 0;
            toasts.show(Object.values(error.fields || {})[0] || error.message, { type: "error" });
        }
    }
    async answer() {
        Object.assign(this.state, { thinking: true, failed: null });
        try {
            const chat = await api.post(`/assistant/chats/${this.id}/answer`);
            this.state.fresh = chat.messages[chat.messages.length - 1].id;
            this.show(chat);
        } catch (error) {
            this.state.failed = error;
        }
        this.state.thinking = false;
    }
    plain(message) {
        return message.body.replace(/^- /gm, "• ");
    }
    /** The answer word by word; the timing is capped so long answers don't make people wait. */
    words(message) {
        const parts = this.plain(message).match(/\S+\s*/g) || [];
        const step = Math.min(WORD_MS, REVEAL_MS / parts.length);
        return parts.map((text, i) => ({ text, delay: Math.round(i * step) }));
    }
    revealed(message) {
        return Math.min(REVEAL_MS, message.body.split(/\s+/).length * WORD_MS);
    }
    /** Doses are shown as the label has them, never in the assistant's words. */
    labels(message) {
        return message.sources.filter((s) => s.kind === "product" && s.section === "dosage");
    }
    /** An emergency the model noticed although the customer's own words did not show it. */
    alarm(message, index) {
        return message.emergency && (message.author === "customer" || !this.state.chat.messages[index - 1]?.emergency);
    }
    openFull(source) {
        const query = new URLSearchParams({ s: source.section, find: source.quote.split("\n")[0].slice(0, 120) });
        router.go(`${source.path}?${query}`);
    }
    async rate(message, helpful) {
        const before = message.feedback;
        message.feedback = helpful ? "up" : "down";
        try {
            await api.post(`/assistant/messages/${message.id}/feedback`, { helpful });
        } catch (error) {
            message.feedback = before;
            toasts.show(error.message, { type: "error" });
        }
    }
    async toVet() {
        if (!this.id) return router.go("/vet/new");
        this.state.toCase = true;
        try {
            const { case_id } = await api.post(`/assistant/chats/${this.id}/case`);
            router.go("/vet/new?id=" + case_id);
        } catch (error) {
            toasts.show(error.message, { type: "error" });
            this.state.toCase = false;
        }
    }
    go(path) {
        router.go(path);
    }
}

registerRoute("/assistant", { component: Assistant, tab: "vet", title: "Assistant", back: "/vet" });
registerRoute("/assistant/:id", { component: Assistant, tab: "vet", title: "Assistant", back: "/assistant" });
