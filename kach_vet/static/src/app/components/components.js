/** @odoo-module **/
// Shared building blocks of the web app. Styles: ../scss/kach_vet_components.scss
import { outbox } from "../core/outbox";
import { router } from "../core/router";
import { useEffect, Component, onMounted, onWillUnmount, useRef, useState } from "@odoo/owl";
import { KachVetIcon } from "../../shared/kach_vet_icons";
import { toasts, network } from "../core/state";

export class Spinner extends Component {
    static template = "kach_vet.Spinner";
    static props = {};
}

export class Button extends Component {
    static template = "kach_vet.Button";
    static components = { Spinner };
    static props = {
        variant: { type: String, optional: true }, // primary | secondary | tertiary | danger
        type: { type: String, optional: true },
        loading: { type: Boolean, optional: true },
        disabled: { type: Boolean, optional: true },
        block: { type: Boolean, optional: true },
        onClick: { type: Function, optional: true },
        slots: Object,
    };
    static defaultProps = { variant: "primary", type: "button" };
    click(ev) {
        if (!this.props.loading && this.props.onClick) this.props.onClick(ev);
    }
}

let fieldId = 0;
export class TextField extends Component {
    static template = "kach_vet.TextField";
    static components = { KachVetIcon };
    static props = {
        label: String, value: { type: String, optional: true }, onInput: Function,
        type: { type: String, optional: true }, error: { type: String, optional: true },
        hint: { type: String, optional: true }, prefix: { type: String, optional: true },
        autocomplete: { type: String, optional: true }, inputmode: { type: String, optional: true },
        maxlength: { type: Number, optional: true }, autofocus: { type: Boolean, optional: true },
    };
    static defaultProps = { type: "text", value: "" };
    setup() {
        this.id = `kach_vet_field_${++fieldId}`;
        this.state = useState({ reveal: false });
        const input = useRef("input");
        onMounted(() => this.props.autofocus && input.el.focus());
    }
    get inputType() {
        return this.props.type === "password" && this.state.reveal ? "text" : this.props.type;
    }
}

export class Segmented extends Component {
    static template = "kach_vet.Segmented";
    static props = { options: Array, value: String, onSelect: Function, label: String };
    get index() {
        return Math.max(0, this.props.options.findIndex((o) => o.id === this.props.value));
    }
}

/** Six boxes over one hidden input, so paste and SMS autofill work. */
export class OtpInput extends Component {
    static template = "kach_vet.OtpInput";
    static props = { value: String, onInput: Function, onComplete: Function, state: { type: String, optional: true } };
    setup() {
        this.input = useRef("input");
        this.boxes = [0, 1, 2, 3, 4, 5];
        onMounted(() => this.input.el.focus());
    }
    change(ev) {
        const value = ev.target.value.replace(/\D/g, "").slice(0, 6);
        ev.target.value = value;
        this.props.onInput(value);
        if (value.length === 6) this.props.onComplete(value);
    }
}

export class Switch extends Component {
    static template = "kach_vet.Switch";
    static props = { label: String, checked: Boolean, onToggle: Function };
}

export class EmptyState extends Component {
    static template = "kach_vet.EmptyState";
    static components = { KachVetIcon };
    static props = { icon: String, title: String, text: { type: String, optional: true }, slots: { type: Object, optional: true } };
}

export class ErrorState extends Component {
    static template = "kach_vet.ErrorState";
    static components = { KachVetIcon, Button };
    static props = { error: Object, onRetry: Function };
}

/** Shimmer placeholder, shown only if loading takes more than 300 ms. */
export class Skeleton extends Component {
    static template = "kach_vet.Skeleton";
    static props = { rows: { type: Number, optional: true } };
    static defaultProps = { rows: 3 };
    setup() {
        this.state = useState({ show: false });
        const timer = setTimeout(() => (this.state.show = true), 300);
        onWillUnmount(() => clearTimeout(timer));
    }
    get list() {
        return [...Array(this.props.rows).keys()];
    }
}

/** Bottom sheet on phones, centred dialog from tablet width. Drag the grabber down to close. */
export class Sheet extends Component {
    static template = "kach_vet.Sheet";
    static components = { KachVetIcon };
    static props = { title: String, onClose: Function, slots: Object };
    setup() {
        this.panel = useRef("panel");
        this.drag = null;
        this.onKey = (ev) => ev.key === "Escape" && this.props.onClose();
        onMounted(() => {
            this.previous = document.activeElement;
            this.panel.el.focus();
            document.addEventListener("keydown", this.onKey);
        });
        onWillUnmount(() => {
            document.removeEventListener("keydown", this.onKey);
            if (this.previous && this.previous.focus) this.previous.focus();
        });
    }
    dragStart(ev) {
        this.drag = ev.clientY;
        ev.target.setPointerCapture(ev.pointerId);
    }
    dragMove(ev) {
        if (this.drag !== null) this.panel.el.style.transform = `translateY(${Math.max(0, ev.clientY - this.drag)}px)`;
    }
    dragEnd(ev) {
        if (this.drag === null) return;
        const far = ev.clientY - this.drag > 90;
        this.drag = null;
        this.panel.el.style.transform = "";
        if (far) this.props.onClose();
    }
}

export class ToastHost extends Component {
    static template = "kach_vet.ToastHost";
    static components = { KachVetIcon };
    static props = {};
    setup() {
        this.toasts = useState(toasts);
        this.network = useState(network);
        this.outbox = useState(outbox);
        // the offline strip takes its own space, so it never hides the header or the back button
        useEffect((shown) => {
            document.documentElement.classList.toggle("kach_vet_is_offline", shown);
        }, () => [!this.network.online || this.outbox.items.length > 0]);
    }
    openSync() {
        router.go("/sync");
    }
}
