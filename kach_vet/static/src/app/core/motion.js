/** @odoo-module **/
import { onMounted, onWillUnmount, useRef } from "@odoo/owl";

export function reducedMotion() {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Count a KPI up from zero in the element bound with t-ref. */
export function useCountUp(ref, value, duration = 600) {
    const el = useRef(ref);
    let frame;
    onMounted(() => {
        const target = Number(value()) || 0;
        if (reducedMotion() || !el.el) return;
        const start = performance.now();
        const step = (now) => {
            const t = Math.min((now - start) / duration, 1);
            el.el.textContent = Math.round(target * (1 - Math.pow(1 - t, 3))).toLocaleString();
            if (t < 1) frame = requestAnimationFrame(step);
        };
        frame = requestAnimationFrame(step);
    });
    onWillUnmount(() => cancelAnimationFrame(frame));
}

/** Scroll to the passage an assistant source points to (?find=its first words) and mark it. */
export function showPassage(root, find, fallback = null) {
    const plain = (text) => text.toLowerCase().replace(/[^\p{L}\p{N}]/gu, ""); // a dose is a table row on the page
    const wanted = plain(find || "");
    if (!root || !wanted) return;
    const found = [...root.querySelectorAll("p, li, tr, h1, h2, h3, h4, blockquote, div")]
        .filter((el) => plain(el.textContent).includes(wanted)).pop() || fallback; // the innermost one comes last
    if (!found) return;
    found.classList.add("kach_vet_ai_found");
    found.scrollIntoView({ block: "center", behavior: reducedMotion() ? "auto" : "smooth" });
}

/** Shake an element (wrong code). */
export function shake(element) {
    if (!element || reducedMotion()) return;
    element.animate(
        [0, -8, 8, -6, 6, -3, 0].map((x) => ({ transform: `translateX(${x}px)` })),
        { duration: 200, easing: "ease-in-out" }
    );
}
