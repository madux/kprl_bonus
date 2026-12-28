/** @odoo-module **/
/* The KachCare look for every staff screen. While a KachCare menu is open the page body carries
 * .kach_vet_desk and the chosen theme, and kach_vet_desk.scss restyles Odoo inside it. Other apps are untouched.
 * The choice is shared with the web app at /app (same localStorage key); dark unless the person chooses otherwise. */
import { Component, reactive, useState } from "@odoo/owl";
import { cookie } from "@web/core/browser/cookie";
import { registry } from "@web/core/registry";
import { KachVetIcon } from "../shared/kach_vet_icons";

const THEME_KEY = "kach_vet_theme";
const ROOT_MENU = "kach_vet.menu_kach_vet_root";
export const kachVetDesk = reactive({
    on: false,
    theme: localStorage.getItem(THEME_KEY) || "dark",
    get dark() {
        return this.theme === "dark" || (this.theme === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
    },
    toggle() {
        this.theme = this.dark ? "light" : "dark";
        localStorage.setItem(THEME_KEY, this.theme);
        this.apply();
    },
    apply() {
        document.body.classList.toggle("kach_vet_desk", this.on);
        document.body.dataset.kach_vetTheme = this.theme;
        // Odoo's graphs read this cookie to pick their label colours
        if (this.on && this.dark) cookie.set("color_scheme", "dark");
        else if (cookie.get("color_scheme")) cookie.delete("color_scheme");
    },
});

registry.category("services").add("kach_vet.desk", {
    dependencies: ["menu", "action"],
    start(env, { menu, action }) {
        const holds = (item, id) => item.actionID === id || item.childrenTree.some((child) => holds(child, id));
        /** Odoo does not mark the open menu in its top bar, so do it here. */
        const mark = () => {
            const id = action.currentController?.action.id;
            const sections = kachVetDesk.on ? menu.getMenuAsTree(menu.getCurrentApp().id).childrenTree : [];
            const open = id && sections.find((section) => holds(section, id));
            for (const el of document.querySelectorAll(".o_main_navbar [data-section]")) {
                const entry = el.closest(".dropdown-toggle") || el;
                entry.classList.toggle("kach_vet_desk_open", !!open && el.dataset.section === String(open.id));
            }
        };
        const update = () => {
            const wasOn = kachVetDesk.on;
            kachVetDesk.on = menu.getCurrentApp()?.xmlid === ROOT_MENU;
            kachVetDesk.apply();
            setTimeout(mark, 60); // after the bar has drawn its entries
            if (kachVetDesk.on !== wasOn) window.dispatchEvent(new Event("resize")); // the bar measures its entries again
        };
        env.bus.addEventListener("MENUS:APP-CHANGED", update);
        env.bus.addEventListener("ACTION_MANAGER:UI-UPDATED", update);
        return kachVetDesk;
    },
});

class KachVetThemeButton extends Component {
    static template = "kach_vet.ThemeButton";
    static components = { KachVetIcon };
    static props = {};
    setup() {
        this.desk = useState(kachVetDesk);
    }
}
registry.category("systray").add("kach_vet.theme", { Component: KachVetThemeButton }, { sequence: 23 });
