/** @odoo-module **/
/* kach_vet (backend): shared helpers, icons, SVG charts and a base for client actions.
 * Every CSS class added by this module starts with kach_vet_. */
import { Component, markup } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { KachVetIcon } from "../shared/kach_vet_icons";

export { KachVetIcon };

// tokens, so charts follow the light and dark themes
export const KACH_VET_PALETTE = ["var(--kach_vet-primary)", "var(--kach_vet-text)", "var(--kach_vet-text-2)", "var(--kach_vet-primary-pressed)", "var(--kach_vet-border)"];

export function esc(v) {
    return String(v === null || v === undefined ? "" : v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

export function money(v, sym = "₦", short = false) {
    v = Number(v || 0);
    const neg = v < 0 ? "-" : "";
    const a = Math.abs(v);
    if (short) {
        if (a >= 1e9) return `${neg}${sym}${(a / 1e9).toFixed(1)}bn`;
        if (a >= 1e6) return `${neg}${sym}${(a / 1e6).toFixed(1)}m`;
        if (a >= 1e3) return `${neg}${sym}${Math.round(a / 1e3)}k`;
    }
    return `${neg}${sym}${Math.round(a).toLocaleString("en-NG")}`;
}

export function initials(name) {
    const p = String(name || "?").split(/\s+/).filter(Boolean);
    return (p.length > 1 ? p[0][0] + p[p.length - 1][0] : (p[0] || "?").slice(0, 2)).toUpperCase();
}

export function avatarHtml(name, size = "") {
    return `<span class="kach_vet_av ${size}">${esc(initials(name))}</span>`;
}

function niceMax(v) {
    if (v <= 0) return 4;
    const p = Math.pow(10, Math.floor(Math.log10(v)));
    const n = v / p;
    if (v <= 20) return Math.ceil(v / 4) * 4; // whole numbers on the four grid lines
    return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p;
}

/** Vertical bars. items: [{label, value}] */
export function colChart(items, { sym = "₦", height = 220, color = "var(--kach_vet-primary)" } = {}) {
    const w = Math.max(860, items.length * 46), h = height, pad = 34, max = niceMax(Math.max(...items.map((i) => i.value), 0));
    const bw = Math.max(10, (w - pad - 10) / Math.max(items.length, 1) - 12);
    let out = "";
    for (let t = 0; t <= 4; t++) {
        const y = h - 24 - ((h - 40) * t) / 4;
        out += `<line x1="${pad}" x2="${w}" y1="${y}" y2="${y}" class="kach_vet_gridline"/><text x="${pad - 6}" y="${y + 4}" text-anchor="end">${esc(money((max * t) / 4, sym, true))}</text>`;
    }
    items.forEach((it, i) => {
        const bh = ((h - 40) * it.value) / max;
        const x = pad + 8 + i * (bw + 12);
        out += `<rect x="${x}" y="${h - 24 - bh}" width="${bw}" height="${Math.max(0, bh)}" rx="4" class="kach_vet_bar" style="fill:${it.color || color}"><title>${esc(it.label)}: ${esc(money(it.value, sym))}</title></rect>`;
        out += `<text x="${x + bw / 2}" y="${h - 8}" text-anchor="middle">${esc(String(it.label).slice(0, 10))}</text>`;
    });
    return markup(`<div class="kach_vet_chart"><svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}">${out}</svg></div>`);
}

/** Line chart. series: [{name, color, values}] labels: [] */
export function lineChart(labels, series, { sym = "₦", height = 230 } = {}) {
    const w = 640, h = height, pad = 40;
    const all = series.flatMap((s) => s.values);
    const max = niceMax(Math.max(...all, 0));
    const x = (i) => pad + ((w - pad - 12) * i) / Math.max(labels.length - 1, 1);
    const y = (v) => h - 26 - ((h - 44) * v) / max;
    let out = "";
    for (let t = 0; t <= 4; t++) {
        const yy = y((max * t) / 4);
        out += `<line x1="${pad}" x2="${w}" y1="${yy}" y2="${yy}" class="kach_vet_gridline"/><text x="${pad - 6}" y="${yy + 4}" text-anchor="end">${esc(money((max * t) / 4, sym, true))}</text>`;
    }
    labels.forEach((l, i) => {
        if (labels.length <= 12 || i % 2 === 0) out += `<text x="${x(i)}" y="${h - 8}" text-anchor="middle">${esc(l)}</text>`;
    });
    for (const s of series) {
        const pts = s.values.map((v, i) => `${x(i)},${y(v)}`).join(" ");
        out += `<polyline points="${pts}" fill="none" style="stroke:${s.color}" stroke-width="2.4" stroke-linejoin="round"/>`;
        s.values.forEach((v, i) => (out += `<circle cx="${x(i)}" cy="${y(v)}" r="3.4" style="fill:var(--kach_vet-card);stroke:${s.color}" stroke-width="2"><title>${esc(labels[i])} · ${esc(s.name)}: ${esc(money(v, sym))}</title></circle>`));
    }
    return markup(`<div class="kach_vet_chart"><svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}">${out}</svg></div>`);
}

/** Donut with legend. items: [{label, value}] */
export function donut(items, { sym = "", size = 170, center = "" } = {}) {
    const total = items.reduce((a, b) => a + b.value, 0) || 1;
    const r = size / 2 - 14, c = size / 2, circ = 2 * Math.PI * r;
    let off = 0, arcs = "";
    items.forEach((it, i) => {
        const len = (it.value / total) * circ;
        arcs += `<circle cx="${c}" cy="${c}" r="${r}" class="kach_vet_arc" style="stroke:${it.color || KACH_VET_PALETTE[i % KACH_VET_PALETTE.length]}" fill="none" stroke-width="22" stroke-dasharray="${len} ${circ - len}" stroke-dashoffset="${-off}" transform="rotate(-90 ${c} ${c})"><title>${esc(it.label)}: ${esc(sym ? money(it.value, sym) : it.value)}</title></circle>`;
        off += len;
    });
    const legend = items.map((it, i) => `<span><i style="background:${it.color || KACH_VET_PALETTE[i % KACH_VET_PALETTE.length]}"></i>${esc(it.label)} <b>${esc(sym ? money(it.value, sym, true) : it.value)}</b></span>`).join("");
    return markup(`<div class="kach_vet_donut"><svg width="${size}" height="${size}">${arcs}<text x="${c}" y="${c + 5}" text-anchor="middle" class="kach_vet_donut_c">${esc(center)}</text></svg><div class="kach_vet_legend kach_vet_legend_col">${legend}</div></div>`);
}

/** Horizontal bars. items: [{label, value}] */
export function hbars(items, { sym = "", color = "var(--kach_vet-primary)", fmt } = {}) {
    const max = Math.max(...items.map((i) => i.value), 1);
    return markup(items.map((it) => `<div class="kach_vet_hbar"><span class="kach_vet_hbar_lb" title="${esc(it.label)}">${esc(it.label)}</span><span class="kach_vet_hbar_tr"><i style="width:${((it.value / max) * 100).toFixed(1)}%;background:${it.color || color}"></i></span><span class="kach_vet_hbar_vl">${esc(fmt ? fmt(it.value) : sym ? money(it.value, sym, true) : it.value)}</span></div>`).join(""));
}

/** Base for kach_vet client actions (dashboards, report pages). */
export class KachVetBase extends Component {
    static components = { KachVetIcon };
    static props = ["*"];
    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");
    }
    open(xmlid, extra = {}) {
        return this.action.doAction(xmlid, extra);
    }
    openRecord(model, id) {
        return this.action.doAction({ type: "ir.actions.act_window", res_model: model, res_id: id, views: [[false, "form"]], target: "current" });
    }
    m(v, short) {
        return money(v, (this.state && this.state.d && this.state.d.currency) || "₦", short);
    }
}
