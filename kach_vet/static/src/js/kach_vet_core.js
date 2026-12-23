/** @odoo-module **/
/* kach_vet (backend): shared helpers, icons, SVG charts and a base for client actions.
 * Every CSS class added by this module starts with kach_vet_. */
import { Component, markup } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";

export const KACH_VET_ICONS = {
  coins: '<circle cx="8" cy="8" r="6"/><path d="M18.09 10.37A6 6 0 1 1 10.34 18"/><path d="M7 6h1v4"/><path d="m16.71 13.88.7.71-2.82 2.82"/>',
  handcoins: '<path d="M11 15h2a2 2 0 1 0 0-4h-3c-.6 0-1.1.2-1.4.6L3 17"/><path d="m7 21 1.6-1.4c.3-.4.8-.6 1.4-.6h4c1.1 0 2.1-.4 2.8-1.2l4.6-4.4a2 2 0 0 0-2.75-2.91l-4.2 3.9"/><path d="m2 16 6 6"/><circle cx="16" cy="9" r="2.9"/><circle cx="6" cy="5" r="3"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>',
  bell: '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/>',
  inbox: '<path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/>',
  list: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  chev: '<path d="m9 18 6-6-6-6"/>', chevd: '<path d="m6 9 6 6 6-6"/>', chevl: '<path d="m15 18-6-6 6-6"/>', chevu: '<path d="m18 15-6-6-6 6"/>',
  dots: '<circle cx="12" cy="5" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="12" cy="19" r="1"/>',
  filter: '<path d="M22 3H2l8 9.46V19l4 2v-8.54L22 3z"/>',
  download: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5M12 15V3"/>',
  upload: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m17 8-5-5-5 5M12 3v12"/>',
  settings: '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>',
  home: '<path d="m3 9 9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M9 22V12h6v10"/>',
  users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21v-1a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v1"/>',
  layers: '<path d="m12 2 10 5-10 5L2 7z"/><path d="m2 17 10 5 10-5M2 12l10 5 10-5"/>',
  sliders: '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/>',
  repeat: '<path d="m17 2 4 4-4 4"/><path d="M3 11v-1a4 4 0 0 1 4-4h14"/><path d="m7 22-4-4 4-4"/><path d="M21 13v1a4 4 0 0 1-4 4H3"/>',
  sparkles: '<path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3z"/>',
  chart: '<path d="M3 3v18h18"/><path d="M18 17V9M13 17V5M8 17v-3"/>',
  pie: '<path d="M21.21 15.89A10 10 0 1 1 8 2.83"/><path d="M22 12A10 10 0 0 0 12 2v10z"/>',
  building: '<rect x="4" y="2" width="16" height="20" rx="2"/><path d="M9 22v-4h6v4M8 6h.01M16 6h.01M12 6h.01M12 10h.01M12 14h.01M16 10h.01M16 14h.01M8 10h.01M8 14h.01"/>',
  folder: '<path d="M4 20h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.93a2 2 0 0 1-1.66-.9l-.82-1.2A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13c0 1.1.9 2 2 2z"/>',
  shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
  file: '<path d="M14.5 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.5z"/><path d="M14 2v6h6M16 13H8M16 17H8M10 9H8"/>',
  wallet: '<path d="M21 12V7H5a2 2 0 0 1 0-4h14v4"/><path d="M3 5v14a2 2 0 0 0 2 2h16v-5"/><path d="M18 12a2 2 0 0 0 0 4h4v-4z"/>',
  piggy: '<path d="M19 5c-1.5 0-2.8 1.4-3 2-3.5-1.5-11-.3-11 5 0 1.8 0 3 2 4.5V20h4v-2h3v2h4v-4c1-.5 1.7-1 2-2h2v-4h-2c0-1-.5-1.5-1-2V5z"/><path d="M2 9v1c0 1.1.9 2 2 2h1"/><path d="M16 11h.01"/>',
  calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
  clock: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
  alert: '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/><path d="M12 9v4M12 17h.01"/>',
  info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4M12 8h.01"/>',
  trend: '<path d="m22 7-8.5 8.5-5-5L2 17"/><path d="M16 7h6v6"/>',
  trendd: '<path d="m22 17-8.5-8.5-5 5L2 7"/><path d="M16 17h6v-6"/>',
  edit: '<path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/>',
  trash: '<path d="M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
  copy: '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  eye: '<path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/>',
  expand: '<path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/>',
  menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  arrowl: '<path d="m12 19-7-7 7-7M19 12H5"/>', arrowr: '<path d="M5 12h14M12 5l7 7-7 7"/>',
  rocket: '<path d="M4.5 16.5c-1.5 1.26-2 5-2 5s3.74-.5 5-2c.71-.84.7-2.13-.09-2.91a2.18 2.18 0 0 0-2.91-.09z"/><path d="m12 15-3-3a22 22 0 0 1 2-3.95A12.88 12.88 0 0 1 22 2c0 2.72-.78 7.5-6 11a22.35 22.35 0 0 1-4 2z"/>',
  link: '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>',
  lock: '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
  play: '<path d="m6 3 14 9-14 9z"/>',
  bank: '<path d="m3 10 9-6 9 6M5 10v8M9 10v8M15 10v8M19 10v8M3 21h18"/>',
  target: '<circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/>',
  scale: '<path d="m16 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1ZM2 16l3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1Z"/><path d="M7 21h10M12 3v18M3 7h2c2 0 5-1 7-2 2 1 5 2 7 2h2"/>',
  receipt: '<path d="M4 2v20l2-1 2 1 2-1 2 1 2-1 2 1 2-1 2 1V2l-2 1-2-1-2 1-2-1-2 1-2-1-2 1Z"/><path d="M16 8h-6a2 2 0 1 0 0 4h4a2 2 0 1 1 0 4H8M12 17.5v-11"/>',
  send: '<path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/>',
  gift: '<rect x="3" y="8" width="18" height="4" rx="1"/><path d="M12 8v13M19 12v7a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-7M7.5 8a2.5 2.5 0 0 1 0-5C11 3 12 8 12 8s1-5 4.5-5a2.5 2.5 0 0 1 0 5"/>',
  undo: '<path d="M3 7v6h6"/><path d="M21 17a9 9 0 0 0-9-9 9 9 0 0 0-6 2.3L3 13"/>',
  cleo: '<circle cx="12" cy="12" r="3"/><path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83"/>',
};

export class KachVetIcon extends Component {
    static template = "kach_vet.KachVetIcon";
    static props = { name: String, size: { type: [Number, String], optional: true }, cls: { type: String, optional: true } };
    get svg() {
        const s = this.props.size || 16;
        return markup(`<svg class="kach_vet_i ${this.props.cls || ""}" width="${s}" height="${s}" viewBox="0 0 24 24">${KACH_VET_ICONS[this.props.name] || ""}</svg>`);
    }
}

export const KACH_VET_PALETTE = ["#e0569f", "#7C3AED", "#2563EB", "#0891B2", "#059669", "#D97706", "#DC2626", "#4F46E5", "#0F766E", "#9A5B00"];
const AV = ["#2563EB", "#7C3AED", "#DB2777", "#0891B2", "#059669", "#D97706", "#DC2626", "#4F46E5"];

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
    const n = String(name || "?");
    let sum = 0;
    for (const ch of n) sum += ch.charCodeAt(0);
    return `<span class="kach_vet_av ${size}" style="background:${AV[sum % AV.length]}">${esc(initials(n))}</span>`;
}

function niceMax(v) {
    if (v <= 0) return 1;
    const p = Math.pow(10, Math.floor(Math.log10(v)));
    const n = v / p;
    return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p;
}

/** Vertical bars. items: [{label, value}] */
export function colChart(items, { sym = "₦", height = 220, color = "#e0569f" } = {}) {
    const w = Math.max(320, items.length * 46), h = height, pad = 34, max = niceMax(Math.max(...items.map((i) => i.value), 0));
    const bw = Math.max(10, (w - pad - 10) / Math.max(items.length, 1) - 12);
    let out = "";
    for (let t = 0; t <= 4; t++) {
        const y = h - 24 - ((h - 40) * t) / 4;
        out += `<line x1="${pad}" x2="${w}" y1="${y}" y2="${y}" stroke="#EEF0F4"/><text x="${pad - 6}" y="${y + 4}" text-anchor="end">${esc(money((max * t) / 4, sym, true))}</text>`;
    }
    items.forEach((it, i) => {
        const bh = ((h - 40) * it.value) / max;
        const x = pad + 8 + i * (bw + 12);
        out += `<rect x="${x}" y="${h - 24 - bh}" width="${bw}" height="${Math.max(0, bh)}" rx="4" fill="${it.color || color}"><title>${esc(it.label)}: ${esc(money(it.value, sym))}</title></rect>`;
        out += `<text x="${x + bw / 2}" y="${h - 8}" text-anchor="middle">${esc(String(it.label).slice(0, 10))}</text>`;
    });
    return markup(`<div class="kach_vet_chart"><svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}" preserveAspectRatio="none">${out}</svg></div>`);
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
        out += `<line x1="${pad}" x2="${w}" y1="${yy}" y2="${yy}" stroke="#EEF0F4"/><text x="${pad - 6}" y="${yy + 4}" text-anchor="end">${esc(money((max * t) / 4, sym, true))}</text>`;
    }
    labels.forEach((l, i) => {
        if (labels.length <= 12 || i % 2 === 0) out += `<text x="${x(i)}" y="${h - 8}" text-anchor="middle">${esc(l)}</text>`;
    });
    for (const s of series) {
        const pts = s.values.map((v, i) => `${x(i)},${y(v)}`).join(" ");
        out += `<polyline points="${pts}" fill="none" stroke="${s.color}" stroke-width="2.4" stroke-linejoin="round"/>`;
        s.values.forEach((v, i) => (out += `<circle cx="${x(i)}" cy="${y(v)}" r="3.4" fill="#fff" stroke="${s.color}" stroke-width="2"><title>${esc(labels[i])} · ${esc(s.name)}: ${esc(money(v, sym))}</title></circle>`));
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
        arcs += `<circle cx="${c}" cy="${c}" r="${r}" fill="none" stroke="${it.color || KACH_VET_PALETTE[i % KACH_VET_PALETTE.length]}" stroke-width="22" stroke-dasharray="${len} ${circ - len}" stroke-dashoffset="${-off}" transform="rotate(-90 ${c} ${c})"><title>${esc(it.label)}: ${esc(sym ? money(it.value, sym) : it.value)}</title></circle>`;
        off += len;
    });
    const legend = items.map((it, i) => `<span><i style="background:${it.color || KACH_VET_PALETTE[i % KACH_VET_PALETTE.length]}"></i>${esc(it.label)} <b>${esc(sym ? money(it.value, sym, true) : it.value)}</b></span>`).join("");
    return markup(`<div class="kach_vet_donut"><svg width="${size}" height="${size}">${arcs}<text x="${c}" y="${c + 5}" text-anchor="middle" class="kach_vet_donut_c">${esc(center)}</text></svg><div class="kach_vet_legend kach_vet_legend_col">${legend}</div></div>`);
}

/** Horizontal bars. items: [{label, value}] */
export function hbars(items, { sym = "", color = "#e0569f", fmt } = {}) {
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
