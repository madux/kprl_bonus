/** @odoo-module **/
// S1-S3: welcome, sign up, sign in by email or phone code.
import { Component, onWillUnmount, useRef, useState } from "@odoo/owl";
import { KachVetIcon } from "../../../shared/kach_vet_icons";
import { Button, TextField, Segmented, OtpInput } from "../../components/components";
import { api } from "../../core/api";
import { router, registerRoute } from "../../core/router";
import { session, toasts } from "../../core/state";
import { shake } from "../../core/motion";

const SLIDES = [
    { icon: "target", title: "Every animal's health in one place", text: "Record vaccines, treatments and weights for your pets, flock or herd." },
    { icon: "file", title: "Learn from KPRL experts", text: "Disease guides, product information and farm tips you can trust." },
    { icon: "send", title: "Help when your animals are sick", text: "Send photos to a vet or technical expert and get advice." },
];

function signedIn(data) {
    session.set(data);
    const next = router.current.query.next;
    router.go(next && next.startsWith("/") && !next.startsWith("//") ? next : "/", { replace: true });
    toasts.show(`Welcome to KachCare, ${data.user.first_name}`, { type: "success" });
}

export class Welcome extends Component {
    static template = "kach_vet.Welcome";
    static components = { Button, KachVetIcon };
    static props = ["*"];
    setup() {
        this.slides = SLIDES;
        this.track = useRef("track");
        this.state = useState({ slide: 0 });
    }
    scrolled(ev) {
        this.state.slide = Math.round(ev.target.scrollLeft / ev.target.clientWidth);
    }
    show(index) {
        this.track.el.scrollTo({ left: index * this.track.el.clientWidth, behavior: "smooth" });
    }
    go(path) {
        router.go(path);
    }
}

export class SignUp extends Component {
    static template = "kach_vet.SignUp";
    static components = { Button, TextField, KachVetIcon };
    static props = ["*"];
    setup() {
        this.state = useState({
            first_name: "", last_name: "", email: "", phone: "", password: "",
            accept_terms: false, accept_marketing: false, errors: {}, message: "", busy: false,
        });
    }
    set(key, value) {
        this.state[key] = value;
        delete this.state.errors[key];
    }
    async submit(ev) {
        ev.preventDefault();
        if (this.state.busy) return;
        Object.assign(this.state, { busy: true, message: "", errors: {} });
        const { first_name, last_name, email, phone, password, accept_terms, accept_marketing } = this.state;
        try {
            signedIn(await api.post("/auth/signup", { first_name, last_name, email, phone, password, accept_terms, accept_marketing }));
        } catch (error) {
            this.state.errors = error.fields;
            this.state.message = error.message;
        } finally {
            this.state.busy = false;
        }
    }
    go(path) {
        router.go(path);
    }
}

export class SignIn extends Component {
    static template = "kach_vet.SignIn";
    static components = { Button, TextField, Segmented, OtpInput, KachVetIcon };
    static props = ["*"];
    setup() {
        this.modes = [{ id: "email", label: "Email" }, { id: "phone", label: "Phone code" }];
        this.otpBox = useRef("otpBox");
        this.state = useState({
            mode: "email", step: "phone", email: "", password: "", phone: "", code: "", codeState: "",
            errors: {}, message: "", busy: false, wait: 0,
        });
        onWillUnmount(() => clearInterval(this.timer));
    }
    set(key, value) {
        this.state[key] = value;
        delete this.state.errors[key];
        this.state.message = "";
    }
    mode(mode) {
        Object.assign(this.state, { mode, step: "phone", errors: {}, message: "", code: "" });
    }
    async run(action) {
        if (this.state.busy) return;
        Object.assign(this.state, { busy: true, message: "", errors: {} });
        try {
            await action();
        } catch (error) {
            this.state.errors = error.fields;
            this.state.message = error.message;
        } finally {
            this.state.busy = false;
        }
    }
    login(ev) {
        ev.preventDefault();
        return this.run(async () => signedIn(await api.post("/auth/login", { email: this.state.email, password: this.state.password })));
    }
    sendCode(ev) {
        if (ev) ev.preventDefault();
        return this.run(async () => {
            const data = await api.post("/auth/otp/request", { phone: this.state.phone });
            Object.assign(this.state, { step: "code", code: "", codeState: "", sentTo: data.phone, wait: data.resend_in });
            clearInterval(this.timer);
            this.timer = setInterval(() => {
                this.state.wait -= 1;
                if (this.state.wait <= 0) clearInterval(this.timer);
            }, 1000);
        });
    }
    verify(code) {
        return this.run(async () => {
            const data = await api.post("/auth/otp/verify", { phone: this.state.sentTo, code });
            if (data.ok) {
                this.state.codeState = "ok";
                signedIn(data);
            } else {
                Object.assign(this.state, { codeState: "bad", code: "", message: data.message });
                shake(this.otpBox.el);
            }
        });
    }
    go(path) {
        router.go(path);
    }
}

registerRoute("/welcome", { component: Welcome, public: true, guest: true, shell: false });
registerRoute("/signup", { component: SignUp, public: true, guest: true, shell: false });
registerRoute("/signin", { component: SignIn, public: true, guest: true, shell: false });
