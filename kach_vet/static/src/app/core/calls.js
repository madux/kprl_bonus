/** @odoo-module **/
// The call that is ringing or open for the signed-in person, kept live over Odoo's bus.
import { reactive } from "@odoo/owl";
import { send } from "./api";
import { canCall, openMedia } from "./line";
import { holdBus, onBus } from "./live";
import { router } from "./router";
import { toasts } from "./state";

const LIVE = ["ringing", "active"];
let release = null;
let ready = null; // a microphone already opened by the tap that starts or answers the call

export const calls = reactive({
    current: null,
    busy: false,
    start() {
        if (release) return;
        release = holdBus();
        this.refresh();
    },
    stop() {
        release?.();
        release = null;
        this.current = null;
    },
    async refresh() {
        try {
            this.current = (await send("GET", "/calls/current")).call;
        } catch {
            // offline: the bus brings the next change
        }
    },
    told(call) {
        if (LIVE.includes(call.state)) this.current = call;
        else if (this.current?.id === call.id) this.current = null;
    },
    /** `about`: { case_id } or { appointment_id }. The microphone is asked for first, so nobody is rung for nothing. */
    async place(kind, about) {
        if (this.busy) return;
        if (!canCall()) return toasts.show(NO_CALLS, { type: "error", time: 8000 });
        this.busy = true;
        let stream = null;
        try {
            stream = await openMedia(kind);
            const call = await send("POST", "/calls", { kind, ...about });
            this.told(call);
            ready = { id: call.id, stream };
            router.go("/call/" + call.id);
        } catch (error) {
            stream?.getTracks().forEach((track) => track.stop());
            toasts.show(mediaProblem(error) || error.message, { type: "error", time: 8000 });
        }
        this.busy = false;
    },
    async answer(call) {
        if (this.busy) return;
        if (!canCall()) return toasts.show(NO_CALLS, { type: "error", time: 8000 });
        this.busy = true;
        try {
            ready = { id: call.id, stream: await openMedia(call.kind) };
            router.go("/call/" + call.id);
        } catch (error) {
            toasts.show(mediaProblem(error) || error.message, { type: "error", time: 8000 });
        }
        this.busy = false;
    },
    async decline(call) {
        this.current = null;
        try {
            await send("POST", `/calls/${call.id}/end`, {});
        } catch {
            this.refresh();
        }
    },
});

onBus("kach_vet.call", (call) => calls.told(call));

export const NO_CALLS = "Calls need a secure (https) address and an up-to-date browser.";

export function mediaProblem(error) {
    if (error.name === "NotAllowedError") return "Allow the microphone and camera for this site in your browser, then try again.";
    if (error.name === "NotFoundError") return "No microphone was found on this device.";
    if (error.name === "NotReadableError") return "Another app is using the microphone or camera. Close it and try again.";
    return null;
}

/** The microphone opened for this call, once. */
export function takeReady(id) {
    const found = ready;
    ready = null;
    if (!found) return null;
    if (found.id === id) return found.stream;
    found.stream.getTracks().forEach((track) => track.stop());
    return null;
}
