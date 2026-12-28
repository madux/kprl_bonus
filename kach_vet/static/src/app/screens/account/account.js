/** @odoo-module **/
// Account, privacy and devices (plan S25).
import { clearDevice, outbox } from "../../core/outbox";
import { Component, onWillStart, useRef, useState } from "@odoo/owl";
import { KachVetIcon } from "../../../shared/kach_vet_icons";
import { Button, EmptyState, ErrorState, OtpInput, Segmented, Sheet, Skeleton, Switch, TextField } from "../../components/components";
import { api, recentRequests } from "../../core/api";
import { router, registerRoute } from "../../core/router";
import { session, theme, toasts } from "../../core/state";
import { day, toJpeg } from "../animals/animals";
import { forgetHome } from "../home/home";
import { when } from "../vet/vet";

const PARTS = { KachVetIcon, Button, EmptyState, ErrorState, OtpInput, Segmented, Sheet, Skeleton, Switch, TextField };
const TYPES = {
    farmer: "Farmer", pet_owner: "Pet owner", vet: "Veterinary professional", distributor: "Distributor", customer: "Customer",
};
const failed = (error) => toasts.show(error.message, { type: "error" });

/** A list of 56px rows with chevrons. Each row: {label, path | href, icon, note}. */
export class Rows extends Component {
    static template = "kach_vet.Rows";
    static components = { KachVetIcon };
    static props = { items: Array };
    go(path) {
        router.go(path);
    }
}

/** Loads one resource for a screen, with its skeleton and error states. */
class LoadedScreen extends Component {
    static components = PARTS;
    static props = ["*"];
    setup() {
        this.session = useState(session);
        this.state = useState({ data: null, error: null, busy: false, errors: {}, problem: "" });
        onWillStart(() => {
            this.load();
        });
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

export class Account extends Component {
    static template = "kach_vet.Account";
    static components = { ...PARTS, Rows };
    static props = ["*"];
    setup() {
        this.session = useState(session);
        this.theme = useState(theme);
        this.outbox = useState(outbox);
        this.themes = [{ id: "system", label: "System" }, { id: "light", label: "Light" }, { id: "dark", label: "Dark" }];
        this.state = useState({ busy: false, sending: false, sent: false, leaving: false, photo: null });
        // the address may have been confirmed in another tab since the page loaded
        api.get("/me").then((data) => data.user && session.set(data)).catch(() => {});
        api.get("/me/profile").then((data) => (this.state.photo = data.photo_url)).catch(() => {});
    }
    get typeLabel() {
        return TYPES[this.session.user.account_type] || "Customer";
    }
    get initials() {
        return (this.session.user.name || "").split(" ").map((p) => p[0]).slice(0, 2).join("").toUpperCase();
    }
    get mine() {
        return [
            ...(this.session.user.distributor ? [{ label: "Distributor orders", path: "/distributor", icon: "layers" }] : []),
            { label: "Orders", path: "/orders", icon: "bag" },
            { label: "Appointments", path: "/appointments", icon: "calendar" },
            { label: "Saved items", path: "/saved", icon: "bookmark" },
            { label: "Reminders", path: "/reminders", icon: "calendar" },
            { label: "My animals", path: "/animals", icon: "target" },
            { label: "My farms", path: "/farms", icon: "building" },
        ];
    }
    get settings() {
        const items = [
            { label: "Profile", path: "/account/profile", icon: "user" },
            { label: "Notifications", path: "/account/notifications", icon: "bell" },
            { label: "Privacy and data", path: "/account/privacy", icon: "lock" },
            { label: "Devices and sessions", path: "/account/devices", icon: "shield" },
            { label: "Recently deleted", path: "/account/deleted", icon: "trash" },
            { label: "Help and support", path: "/account/help", icon: "info" },
        ];
        return this.session.user.is_staff ? items.filter((i) => i.path !== "/account/deleted") : items;
    }
    get about() {
        const config = this.session.config;
        return [
            { label: "About KPRL", href: config.about_url },
            { label: "Terms of Use", href: config.terms_url },
            { label: "Privacy Policy", href: config.privacy_url },
        ].filter((i) => i.href).map((i) => ({ ...i, icon: "file" }));
    }
    async sendLink() {
        this.state.sending = true;
        try {
            const result = await api.post("/me/email/verification");
            if (result.verified) session.user.email_verified = true;
            else this.state.sent = true;
        } catch (error) {
            failed(error);
        }
        this.state.sending = false;
    }
    go(path) {
        router.go(path);
    }
    async signOut() {
        this.state.busy = true;
        try {
            const data = await api.post("/auth/logout");
            if (data.ok) {
                await clearDevice();
                forgetHome();
                window.location.assign("/app/signin");
            }
        } catch (error) {
            failed(error);
            this.state.busy = false;
        }
    }
}

class Profile extends LoadedScreen {
    static template = "kach_vet.Profile";
    setup() {
        super.setup();
        this.state.form = {};
        this.state.states = [];
        this.state.phone = null;
        this.file = useRef("file");
    }
    async fetch() {
        const [profile, states] = await Promise.all([api.get("/me/profile"), api.get("/states")]);
        this.state.states = states;
        this.fill(profile);
        return profile;
    }
    fill(profile) {
        this.state.form = {
            first_name: profile.first_name, last_name: profile.last_name, email: profile.email || "", password: "",
            state_id: profile.state_id, lga: profile.lga || "", keeps_pets: profile.keeps_pets, has_farm: profile.has_farm,
        };
    }
    set(key, value) {
        this.state.form[key] = value;
        delete this.state.errors[key];
    }
    get emailChanged() {
        return this.state.form.email.trim().toLowerCase() !== (this.state.data.email || "").toLowerCase();
    }
    get canChooseType() {
        return !["vet", "distributor"].includes(this.state.data.account_type);
    }
    /** The header and tab bar read the session, so refresh it after a change. */
    async refreshSession() {
        const me = await api.get("/me");
        if (me.user) session.set(me);
    }
    async save() {
        this.state.busy = true;
        this.state.errors = {};
        this.state.problem = "";
        const body = { ...this.state.form };
        if (!this.emailChanged) {
            delete body.email;
            delete body.password;
        }
        try {
            const data = await api.patch("/me/profile", body);
            this.state.data = data;
            this.fill(data);
            await this.refreshSession();
            toasts.show("Profile saved", { type: "success" });
        } catch (error) {
            this.state.errors = error.fields || {};
            this.state.problem = Object.keys(this.state.errors).length ? "" : error.message;
        }
        this.state.busy = false;
    }
    async photo(file) {
        try {
            this.state.data = await api.post("/me/avatar", { image: file ? await toJpeg(file) : null });
        } catch (error) {
            failed(error);
        }
        this.file.el.value = "";
    }
    startPhone() {
        this.state.phone = { number: "", code: "", old_code: "", sent: false, sentToOld: false, errors: {}, busy: false };
    }
    async sendPhone() {
        const sheet = this.state.phone;
        sheet.busy = true;
        sheet.errors = {};
        try {
            const body = { phone: sheet.number };
            if (sheet.sent) Object.assign(body, { code: sheet.code, old_code: sheet.old_code });
            const data = await api.post("/me/phone", body);
            if (!data.ok) sheet.errors = { [data.field]: data.message };
            else if (!sheet.sent) Object.assign(sheet, { sent: true, sentToOld: data.sent_to_old });
            else {
                this.state.data.phone = data.phone;
                this.state.phone = null;
                await this.refreshSession();
                toasts.show("Phone number changed", { type: "success" });
                return;
            }
        } catch (error) {
            sheet.errors = Object.keys(error.fields || {}).length ? error.fields : { phone: error.message };
        }
        sheet.busy = false;
    }
}

class NotificationSettings extends LoadedScreen {
    static template = "kach_vet.NotificationSettings";
    setup() {
        super.setup();
        this.topics = [
            { id: "reminder", label: "Care reminders" }, { id: "case", label: "Case replies" },
            { id: "content", label: "New content" }, { id: "product", label: "Product news" },
        ];
        this.channels = [{ id: "push", label: "Pop-up" }, { id: "sms", label: "SMS" }, { id: "email", label: "Email" }];
    }
    fetch() {
        return api.get("/me/preferences");
    }
    async change(body) {
        try {
            this.state.data = await api.patch("/me/preferences", body);
        } catch (error) {
            failed(error);
        }
    }
    toggle(topic, channel) {
        const value = !this.state.data.notifications[topic][channel];
        this.state.data.notifications[topic][channel] = value; // the thumb slides at once
        this.change({ notifications: { [topic]: { [channel]: value } } });
    }
    extra(key) {
        const value = !this.state.data.extras[key];
        this.state.data.extras[key] = value;
        this.change({ extras: { [key]: value } });
    }
    quiet(key, value) {
        if (value === "") return;
        this.state.data.quiet[key] = value;
        this.change({ quiet: { [key]: value } });
    }
}

class Privacy extends LoadedScreen {
    static template = "kach_vet.Privacy";
    setup() {
        super.setup();
        this.day = day;
        this.when = when;
    }
    async fetch() {
        const [prefs, exported] = await Promise.all([api.get("/me/preferences"), api.get("/me/export")]);
        return { consents: prefs.consents, export: exported.export };
    }
    async consent(type) {
        const granted = !this.state.data.consents[type];
        this.state.data.consents[type] = granted;
        try {
            await api.post("/me/consents", { type, granted });
        } catch (error) {
            this.state.data.consents[type] = !granted;
            failed(error);
        }
    }
    async requestExport() {
        this.state.busy = true;
        try {
            this.state.data.export = (await api.post("/me/export")).export;
        } catch (error) {
            failed(error);
        }
        this.state.busy = false;
    }
}

class DeleteAccount extends LoadedScreen {
    static template = "kach_vet.DeleteAccount";
    setup() {
        super.setup();
        this.state.code = "";
        this.state.sent = false;
        this.state.due = null;
        this.day = day;
    }
    fetch() {
        return api.get("/me/delete-request");
    }
    async send(code) {
        if (this.state.busy) return;
        this.state.busy = true;
        this.state.problem = "";
        try {
            const data = await api.post("/me/delete-request", code ? { code } : {});
            if (data.code_sent) this.state.sent = true;
            else if (data.ok) {
                forgetHome();
                this.state.due = data.due.slice(0, 10);
            } else this.state.problem = data.message;
        } catch (error) {
            this.state.problem = error.message;
        }
        this.state.busy = false;
    }
    leave() {
        window.location.assign("/app/welcome");
    }
}

class Devices extends LoadedScreen {
    static template = "kach_vet.Devices";
    setup() {
        super.setup();
        this.when = when;
        this.state.ending = null;
    }
    fetch() {
        return api.get("/me/sessions");
    }
    async end() {
        const device = this.state.ending;
        this.state.busy = true;
        try {
            const data = await api.delete("/me/sessions/" + device.id);
            if (data.signed_out) {
                forgetHome();
                window.location.assign("/app/signin");
                return;
            }
            this.state.data = this.state.data.filter((d) => d.id !== device.id);
            this.state.ending = null;
        } catch (error) {
            failed(error);
        }
        this.state.busy = false;
    }
}

class Deleted extends LoadedScreen {
    static template = "kach_vet.Deleted";
    setup() {
        super.setup();
        this.day = day;
    }
    fetch() {
        return api.get("/me/deleted");
    }
    async restore(item) {
        try {
            await api.post(`/${item.kind}s/${item.id}/restore`);
            this.state.data = this.state.data.filter((i) => i !== item);
            forgetHome();
            toasts.show(`${item.name} restored`, { type: "success" });
        } catch (error) {
            failed(error);
        }
    }
}

class Help extends Component {
    static template = "kach_vet.Help";
    static components = { ...PARTS, Rows };
    static props = ["*"];
    setup() {
        this.session = useState(session);
    }
    get contacts() {
        const config = this.session.config;
        const items = [];
        if (config.support_whatsapp) {
            items.push({ label: "WhatsApp chat", href: "https://wa.me/" + config.support_whatsapp.replace(/\D/g, ""), icon: "send" });
        }
        if (config.support_phone) items.push({ label: "Call " + config.support_phone, href: "tel:" + config.support_phone, icon: "bell" });
        if (config.support_email) {
            items.push({ label: "Email " + config.support_email, href: "mailto:" + config.support_email, icon: "inbox" });
            // the version and the latest request references help KPRL find what went wrong
            const details = `\n\n---\nKachCare ${config.app_version}\nRequests: ${recentRequests.join(", ")}\n${navigator.userAgent}`;
            items.push({
                label: "Report a problem", icon: "alert",
                href: `mailto:${config.support_email}?subject=${encodeURIComponent("KachCare problem")}&body=${encodeURIComponent(details)}`,
            });
        }
        return items;
    }
}

/** Shown over everything when the Terms or Privacy Policy changed since the person last agreed. */
export class ConsentSheet extends Component {
    static template = "kach_vet.ConsentSheet";
    static components = PARTS;
    static props = {};
    setup() {
        this.session = useState(session);
        this.state = useState({ busy: false });
    }
    stay() {} // the choice is agree or sign out
    async agree() {
        this.state.busy = true;
        try {
            await api.post("/me/consents", { accept_policy: true });
            session.user.needs_consent = false;
        } catch (error) {
            failed(error);
        }
        this.state.busy = false;
    }
    async signOut() {
        await api.post("/auth/logout");
        await clearDevice();
        forgetHome();
        window.location.assign("/app/signin");
    }
}

registerRoute("/account", { component: Account, title: "Account", back: "/" });
for (const [path, component, title] of [
    ["profile", Profile, "Profile"], ["notifications", NotificationSettings, "Notification settings"],
    ["privacy", Privacy, "Privacy and data"], ["delete", DeleteAccount, "Delete account"],
    ["devices", Devices, "Devices and sessions"], ["deleted", Deleted, "Recently deleted"], ["help", Help, "Help and support"],
]) {
    registerRoute("/account/" + path, { component, title, back: path === "delete" ? "/account/privacy" : "/account" });
}
