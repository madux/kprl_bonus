/** @odoo-module **/
// Cart, checkout and orders (plan "Phase 2").
import { Component, onWillUnmount, reactive, useState } from "@odoo/owl";
import { KachVetIcon } from "../../../shared/kach_vet_icons";
import { Button, EmptyState, ErrorState, Segmented, Skeleton, TextField } from "../../components/components";
import { api } from "../../core/api";
import { reducedMotion } from "../../core/motion";
import { router, registerRoute } from "../../core/router";
import { session, toasts } from "../../core/state";

const PARTS = { KachVetIcon, Button, EmptyState, ErrorState, Segmented, Skeleton, TextField };

export const naira = (kobo, currency = "NGN") =>
    new Intl.NumberFormat("en-NG", { style: "currency", currency, currencyDisplay: "narrowSymbol", maximumFractionDigits: kobo % 100 ? 2 : 0 }).format(kobo / 100);
const day = (iso) => (iso ? new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : "");
const requestId = () => (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(16).slice(2)}`);
const fail = (error) => toasts.show(error.message, { type: "error" });

/** The number on the cart button. */
export const cartState = reactive({
    count: 0,
    async refresh() {
        if (!session.user) return (this.count = 0);
        try {
            this.count = (await api.get("/cart/count")).count;
        } catch {
            // offline: keep what we showed
        }
    },
});

/** The product picture flies to the cart button. */
function flyToCart(from) {
    const to = document.querySelector(".kach_vet_cartbutton");
    if (!from || !to || reducedMotion()) return;
    const a = from.getBoundingClientRect(), b = to.getBoundingClientRect();
    const dot = Object.assign(document.createElement("span"), { className: "kach_vet_fly" });
    dot.style.left = `${a.left + a.width / 2}px`;
    dot.style.top = `${a.top}px`;
    document.body.appendChild(dot);
    dot.animate([{ transform: "translate(0, 0) scale(1)" },
                 { transform: `translate(${b.left - a.left - a.width / 2 + 24}px, ${b.top - a.top + 24}px) scale(.3)` }],
                { duration: 550, easing: "cubic-bezier(.5,-.3,.7,1)" }).onfinish = () => dot.remove();
}

/** Price, pack, quantity and "Add to cart" on the product page. */
export class BuyBox extends Component {
    static template = "kach_vet.BuyBox";
    static components = PARTS;
    static props = ["shop"];
    setup() {
        this.naira = naira;
        this.state = useState({ variant: String(this.props.shop.variants[0].id), quantity: 1, busy: false });
    }
    get variant() {
        return this.props.shop.variants.find((v) => String(v.id) === this.state.variant);
    }
    get packs() {
        return this.props.shop.variants.map((v, i) => ({ id: String(v.id), label: v.label || `Option ${i + 1}` }));
    }
    step(by) {
        this.state.quantity = Math.min(999, Math.max(1, this.state.quantity + by));
    }
    async add(ev) {
        if (!session.user) return router.go("/signin?next=" + encodeURIComponent(router.current.path));
        const button = ev.currentTarget || ev.target;
        this.state.busy = true;
        try {
            const cart = await api.post("/cart/lines", { product_id: this.variant.id, add: this.state.quantity });
            flyToCart(button);
            cartState.count = cart.count;
            toasts.show("Added to cart", { type: "success" });
        } catch (error) {
            fail(error);
        }
        this.state.busy = false;
    }
    async notify() {
        if (!session.user) return router.go("/signin?next=" + encodeURIComponent(router.current.path));
        try {
            await api.post("/stock-alerts", { product_id: this.variant.id });
            toasts.show("We'll tell you when it is back", { type: "success" });
        } catch (error) {
            fail(error);
        }
    }
    ask() {
        router.go("/vet/new");
    }
}

export class Loader extends Component {
    setup() {
        this.naira = naira;
        this.day = day;
        this.state = useState({ data: null, error: null, busy: false });
        this.load();
    }
    async load() {
        this.state.error = null;
        try {
            this.state.data = await this.fetch();
        } catch (error) {
            this.state.error = error;
        }
    }
    go(path) {
        router.go(path);
    }
}

class Cart extends Loader {
    static template = "kach_vet.Cart";
    static components = PARTS;
    static props = ["*"];
    async fetch() {
        const cart = await api.get("/cart");
        cartState.count = cart.count;
        return cart;
    }
    async set(line, quantity) {
        this.state.busy = true;
        try {
            this.state.data = await api.post("/cart/lines", { product_id: line.variant_id, quantity });
            cartState.count = this.state.data.count;
        } catch (error) {
            fail(error);
        }
        this.state.busy = false;
    }
    get blocked() {
        return this.state.data.lines.some((line) => line.problem);
    }
}

class Checkout extends Loader {
    static template = "kach_vet.Checkout";
    static components = PARTS;
    static props = ["*"];
    setup() {
        super.setup();
        this.form = useState({ fulfilment: "delivery", address: null, pickup: null, payment: "paystack",
                               adding: false, street: "", landmark: "", lga: "", state_id: "", phone: session.user.phone || "", errors: {} });
        this.key = requestId();
        this.ways = [{ id: "delivery", label: "Delivery" }, { id: "pickup", label: "Pick up" }];
    }
    async fetch() {
        const [cart, options] = await Promise.all([api.get("/cart"), api.get("/checkout/options" + (this.pickState ? "?state=" + this.pickState : ""))]);
        if (this.form) {
            if (!options.addresses.some((a) => a.id === this.form.address)) this.form.address = options.addresses[0]?.id || null;
            if (!options.can_pay_online && options.can_pay_on_delivery) this.form.payment = "cod";
        }
        return { cart, options };
    }
    chooseState(id) {
        this.pickState = id;
        this.form.pickup = null;
        this.load();
    }
    get fee() {
        if (this.form.fulfilment !== "delivery") return 0;
        const address = this.state.data.options.addresses.find((a) => a.id === this.form.address);
        return address ? address.fee_kobo : null;
    }
    get total() {
        return this.state.data.cart.items_kobo + (this.fee || 0);
    }
    get ready() {
        const where = this.form.fulfilment === "delivery" ? this.form.address && this.fee : this.form.pickup;
        const options = this.state.data.options;
        return where && (this.form.payment === "cod" ? options.can_pay_on_delivery : options.can_pay_online)
            && this.state.data.cart.lines.length && !this.state.data.cart.lines.some((l) => l.problem);
    }
    async saveAddress() {
        this.state.busy = true;
        this.form.errors = {};
        try {
            const { street, landmark, lga, state_id, phone } = this.form;
            const added = await api.post("/addresses", { street, landmark, lga, state_id: Number(state_id), phone });
            this.form.address = added.id;
            this.form.adding = false;
            await this.load();
        } catch (error) {
            this.form.errors = error.fields || {};
            fail(error);
        }
        this.state.busy = false;
    }
    async place() {
        this.state.busy = true;
        try {
            const result = await api.post("/checkout", {
                fulfilment: this.form.fulfilment, payment: this.form.payment,
                address_id: this.form.address, pickup_id: this.form.pickup,
            }, this.key);
            if (result.price_changed) {
                toasts.show("A price changed. Check your cart.", { type: "error" });
                return router.go("/cart");
            }
            cartState.count = 0;
            if (result.pay_url) return window.location.assign(result.pay_url);
            router.go("/orders/" + result.order_id);
        } catch (error) {
            this.key = requestId();
            fail(error);
        }
        this.state.busy = false;
    }
}

class Orders extends Loader {
    static template = "kach_vet.Orders";
    static components = PARTS;
    static props = ["*"];
    async fetch() {
        return api.get("/orders?limit=50");
    }
}

class OrderDetail extends Loader {
    static template = "kach_vet.OrderDetail";
    static components = PARTS;
    static props = ["*"];
    setup() {
        this.id = Number(router.current.params.id);
        super.setup();
        // coming back from Paystack's page with the browser's back button
        const back = (ev) => ev.persisted && this.load();
        window.addEventListener("pageshow", back);
        onWillUnmount(() => window.removeEventListener("pageshow", back));
    }
    async fetch() {
        const order = await api.get(`/orders/${this.id}`);
        document.title = `${order.name} · KachCare`;
        // still unpaid: ask the server to ask Paystack
        return order.can_pay ? api.post(`/orders/${this.id}/verify`, {}).catch(() => order) : order;
    }
    async act(action) {
        this.state.busy = true;
        try {
            const result = await api.post(`/orders/${this.id}/${action}`, {});
            if (result.pay_url) return window.location.assign(result.pay_url);
            if (action === "reorder") {
                if (result.left_out.length) toasts.show("Not available now: " + result.left_out.join(", "), { type: "error" });
                await cartState.refresh();
                return router.go("/cart");
            }
            this.state.data = result;
        } catch (error) {
            fail(error);
        }
        this.state.busy = false;
    }
    help() {
        const order = this.state.data;
        router.go(`/vet/new?subject=${encodeURIComponent("Help with order " + order.name)}&product=${order.lines[0]?.product_id || ""}`);
    }
}

registerRoute("/cart", { component: Cart, title: "Cart", back: "/products" });
registerRoute("/checkout", { component: Checkout, title: "Checkout", back: "/cart" });
registerRoute("/orders", { component: Orders, title: "Orders", back: "/account" });
registerRoute("/orders/:id", { component: OrderDetail, title: "Order", back: "/orders" });
