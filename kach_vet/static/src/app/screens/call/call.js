/** @odoo-module **/
// Voice and video calls (plan S23, Phase 4): the call screen, the ring, and the bar back to an open call.
import { Component, onMounted, onWillUnmount, useEffect, useRef, useState } from "@odoo/owl";
import { KachVetIcon } from "../../../shared/kach_vet_icons";
import { Button } from "../../components/components";
import { send } from "../../core/api";
import { calls, mediaProblem, NO_CALLS, takeReady } from "../../core/calls";
import { canCall, Line, openMedia } from "../../core/line";
import { holdBus, onBus } from "../../core/live";
import { reducedMotion } from "../../core/motion";
import { registerRoute, router } from "../../core/router";
import { session } from "../../core/state";

const initials = (name) => (name || "").split(" ").filter(Boolean).map((p) => p[0]).slice(0, 2).join("").toUpperCase();
const clock = (seconds) => {
    const two = (n) => String(n).padStart(2, "0");
    const hours = Math.floor(seconds / 3600);
    return `${hours ? hours + ":" : ""}${two(Math.floor(seconds / 60) % 60)}:${two(seconds % 60)}`;
};
const lasted = (seconds) => (seconds < 60 ? `${seconds} sec` : `${Math.round(seconds / 60)} min`);

export class CallScreen extends Component {
    static template = "kach_vet.CallScreen";
    static components = { Button, KachVetIcon };
    static props = ["*"];
    setup() {
        this.id = Number(router.current.params.id);
        this.session = useState(session);
        this.initials = initials;
        this.state = useState({
            step: "loading", call: null, phase: "waiting", problem: null, muted: false, camera: false, facing: "user", cameras: 0,
            peer: { muted: false, camera: false }, seconds: 0, tracks: 0, busy: false,
        });
        this.line = null;
        this.remoteEl = useRef("remote");
        this.soundEl = useRef("sound");
        this.ownEl = useRef("own");
        const release = holdBus(); // someone opened by link has no app around this screen
        const off = onBus("kach_vet.call", (call) => call.id === this.id && this.told(call));
        const ticking = setInterval(() => this.tick(), 1000);
        // every change of screen can bring new video elements
        useEffect(() => this.attach());
        onMounted(() => this.open());
        onWillUnmount(() => {
            const open = this.line && this.state.step === "call";
            this.line?.close();
            off();
            release();
            clearInterval(ticking);
            if (open) send("POST", `/calls/${this.id}/end`, {}).catch(() => {}); // leaving the screen is hanging up
        });
    }
    async open() {
        const stream = takeReady(this.id);
        try {
            this.state.call = await send("GET", "/calls/" + this.id);
        } catch (error) {
            stream?.getTracks().forEach((track) => track.stop());
            return this.fail(error.status === 404 ? "This call has ended, or the link was already used." : error.message);
        }
        if (this.over) {
            stream?.getTracks().forEach((track) => track.stop());
            this.state.step = "ended";
        } else if (stream) this.join(stream);
        else this.state.step = canCall() ? "lobby" : "problem";
        if (this.state.step === "problem") this.state.problem = NO_CALLS;
    }
    get over() {
        return !["ringing", "active"].includes(this.state.call?.state);
    }
    /** After a reload or from a link, a tap is needed before a browser plays sound. */
    async enter() {
        this.state.busy = true;
        this.state.problem = null;
        try {
            await this.join(await openMedia(this.state.call.kind));
        } catch (error) {
            this.state.problem = mediaProblem(error) || error.message;
        }
        this.state.busy = false;
    }
    async join(stream) {
        this.line = new Line(this.id, stream, {
            onChange: (change) => this.changed(change),
            onError: (error) => this.lost(error),
        });
        this.state.camera = !!this.line.video;
        this.state.step = "call";
        try {
            this.state.call = await this.line.join();
        } catch (error) {
            this.lost(error);
        }
        navigator.mediaDevices.enumerateDevices().then((found) => (this.state.cameras = found.filter((d) => d.kind === "videoinput").length)).catch(() => {});
    }
    changed({ phase, peerState }) {
        if (phase) this.state.phase = phase;
        if (peerState) this.state.peer = peerState;
        this.state.tracks += 1;
    }
    told(call) {
        this.state.call = call;
        if (this.over) this.finish();
        else this.line?.meet(call.peer);
    }
    async lost(error) {
        if (this.state.step !== "call") return;
        if (error.code === "moved") return this.fail(error.message);
        try {
            this.state.call = await send("GET", "/calls/" + this.id);
        } catch {
            return this.fail("This call has ended.");
        }
        if (this.over) this.finish();
        else if (error.status) this.fail(error.message);
        else this.state.phase = "lost";
    }
    fail(message) {
        this.line?.close();
        this.line = null;
        this.state.problem = message;
        this.state.step = "problem";
    }
    finish() {
        this.line?.close();
        this.line = null;
        this.state.step = "ended";
    }
    tick() {
        const from = this.state.call?.answered_on;
        if (this.state.step !== "call" || !from) return;
        this.state.seconds = Math.max(0, Math.round((Date.now() - new Date(from)) / 1000));
    }
    attach() {
        const own = this.ownEl.el;
        if (own && this.line && own.srcObject !== this.line.stream) own.srcObject = this.line.stream;
        // the picture is silent (the sound has its own element), and nobody hears themselves
        for (const el of [own, this.remoteEl.el]) if (el) el.muted = true;
        for (const el of [this.remoteEl.el, this.soundEl.el]) {
            if (el && this.line && el.srcObject !== this.line.remote) el.srcObject = this.line.remote;
            if (el?.paused) el.play().catch(() => {});
        }
    }
    get status() {
        const { call, phase, seconds } = this.state;
        if (call.state === "ringing") return call.mine ? "Ringing…" : "Connecting…";
        if (phase === "live") return clock(seconds);
        if (phase === "lost") return "Reconnecting…";
        return phase === "waiting" ? `Waiting for ${call.name}…` : "Connecting…";
    }
    get outcome() {
        const { state, seconds, mine, name } = this.state.call;
        if (state === "ended") return `Call ended · ${lasted(seconds)}`;
        if (state === "declined") return mine ? `${name} could not take the call` : "Call declined";
        return mine ? `${name} did not answer` : "Missed call";
    }
    mute() {
        this.state.muted = !this.state.muted;
        this.line.setMuted(this.state.muted);
    }
    async setCamera(on, facing = this.state.facing) {
        if (this.state.busy) return;
        this.state.busy = true;
        this.state.problem = null;
        try {
            await this.line.setCamera(on, facing);
            this.state.facing = facing;
        } catch (error) {
            this.state.problem = mediaProblem(error) || "The camera could not be turned on.";
        }
        this.state.camera = !!this.line?.video;
        this.state.busy = false;
    }
    flip() {
        this.setCamera(true, this.state.facing === "user" ? "environment" : "user");
    }
    async hangUp() {
        this.state.busy = true;
        this.line?.close();
        try {
            this.state.call = await send("POST", `/calls/${this.id}/end`, {});
        } catch {
            this.state.call = { ...this.state.call, state: "ended", seconds: Math.max(1, this.state.seconds) };
        }
        this.finish();
        this.state.busy = false;
    }
    get back() {
        const call = this.state.call;
        if (!this.session.user) return null; // opened from the phone app: there is no app here to go back to
        if (!call) return { path: "/", label: "Go home" };
        if (call.pro) {
            return call.case_id ? { path: "/pro/cases/" + call.case_id, label: "Write the summary" } : { path: "/pro?queue=appointments", label: "Back to appointments" };
        }
        return call.case_id ? { path: "/vet/cases/" + call.case_id, label: "Back to the request" } : { path: "/appointments/" + call.appointment_id, label: "Back to the appointment" };
    }
    leave() {
        router.go(this.back.path, { replace: true });
    }
}

/** Rings on top of whatever is open. */
export class CallRing extends Component {
    static template = "kach_vet.CallRing";
    static components = { KachVetIcon };
    static props = {};
    setup() {
        this.initials = initials;
        this.calls = useState(calls);
        this.router = useState(router);
        const answer = useRef("answer");
        useEffect((ringing) => {
            if (!ringing) return;
            const before = document.activeElement;
            answer.el?.focus();
            const quiet = ring();
            const late = setTimeout(() => calls.refresh(), Math.max(0, new Date(calls.current.ring_until) - Date.now()) + 1500);
            return () => {
                clearTimeout(late);
                quiet();
                before?.focus?.();
            };
        }, () => [this.ringing]);
        onMounted(() => calls.start());
        onWillUnmount(() => calls.stop());
    }
    get away() {
        const call = this.calls.current;
        return call && this.router.current.path !== "/call/" + call.id ? call : null;
    }
    get ringing() {
        return this.away?.state === "ringing" && !this.away.mine ? this.away.id : null;
    }
}

/** Two soft notes every two seconds, and a buzz on phones. Browsers may keep it silent until the page is touched. */
function ring() {
    let sound = null;
    try {
        sound = new AudioContext();
    } catch {
        // no sound on this device
    }
    const play = () => {
        if (!reducedMotion()) navigator.vibrate?.([200, 100, 200]);
        if (sound?.state !== "running") return void sound?.resume().catch(() => {});
        [523, 659].forEach((note, i) => {
            const tone = sound.createOscillator();
            const level = sound.createGain();
            const at = sound.currentTime + i * 0.22;
            tone.frequency.value = note;
            level.gain.setValueAtTime(0, at);
            level.gain.linearRampToValueAtTime(0.12, at + 0.03);
            level.gain.exponentialRampToValueAtTime(0.001, at + 0.5);
            tone.connect(level).connect(sound.destination);
            tone.start(at);
            tone.stop(at + 0.55);
        });
    };
    play();
    const timer = setInterval(play, 2000);
    return () => {
        clearInterval(timer);
        navigator.vibrate?.(0);
        sound?.close().catch(() => {});
    };
}

registerRoute("/call/:id", { component: CallScreen, public: true, shell: false, title: "Call" });
