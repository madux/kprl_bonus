/** @odoo-module **/
// The media side of one call: a direct browser-to-browser connection (WebRTC). Odoo gives the relay
// servers and passes the connection details between the two; the sound and picture never reach it.
import { ApiError, send } from "./api";
import { onBus } from "./live";

const PING_MS = 20000;
const OFFER_WAIT_MS = 2500;
const LOST_MS = 6000;

export const canCall = () => !!(window.RTCPeerConnection && navigator.mediaDevices?.getUserMedia);

/** The microphone, and the camera for a video call. A video call without a camera goes on with sound only. */
export async function openMedia(kind) {
    const audio = { echoCancellation: true, noiseSuppression: true };
    if (kind === "video") {
        try {
            return await navigator.mediaDevices.getUserMedia({ audio, video: { facingMode: "user" } });
        } catch (error) {
            if (error.name === "NotAllowedError") throw error;
        }
    }
    return navigator.mediaDevices.getUserMedia({ audio });
}

export class Line {
    /** `onChange({ phase, peerState })`: phase is waiting, connecting, live or lost. */
    constructor(id, stream, { onChange, onError }) {
        Object.assign(this, { id, stream, onChange, onError });
        this.remote = new MediaStream();
        this.pc = null;
        this.sessionId = null;
        this.peer = null;
        this.early = []; // what arrives before the server has told us our own session
        this.candidates = [];
        this.outgoing = [];
        this.sending = false;
        this.closed = false;
        this.work = Promise.resolve();
        this.stopListening = onBus("discuss.channel.rtc.session/peer_notification", (message) => this.receive(message));
        // Odoo closed our session: the call was opened on another device
        this.stopEnded = onBus("discuss.channel.rtc.session/ended", ({ sessionId }) => {
            if (sessionId === this.sessionId && !this.closed) this.onError(new ApiError(409, { code: "moved", message: "This call was opened on another device." }));
        });
    }
    get audio() {
        return this.stream.getAudioTracks()[0] || null;
    }
    get video() {
        return this.stream.getVideoTracks()[0] || null;
    }
    async join() {
        const joined = await send("POST", `/calls/${this.id}/join`, {});
        if (this.closed) return joined.call;
        this.iceServers = joined.ice_servers;
        this.sessionId = joined.session_id;
        this.timer = setInterval(() => this.ping(), PING_MS);
        this.early.splice(0).forEach((message) => this.receive(message));
        if (joined.call.peer) this.offerTo(joined.call.peer); // whoever joins second starts
        else this.onChange({ phase: "waiting" });
        this.ping();
        return joined.call;
    }
    /** The server says who is there. Normally their offer follows; if both joined at once, one of us makes it. */
    meet(peer) {
        if (this.closed || !this.sessionId || !peer || peer === this.peer) return;
        clearTimeout(this.offerTimer);
        this.offerTimer = setTimeout(() => {
            if (!this.closed && peer !== this.peer && this.sessionId > peer) this.offerTo(peer);
        }, OFFER_WAIT_MS);
    }
    connect(peer) {
        this.pc?.close();
        clearTimeout(this.lostTimer);
        this.peer = peer;
        this.candidates = [];
        this.remote.getTracks().forEach((track) => this.remote.removeTrack(track));
        const pc = new RTCPeerConnection({ iceServers: this.iceServers });
        this.pc = pc;
        pc.onicecandidate = (ev) => ev.candidate && pc === this.pc && this.signal({ type: "candidate", candidate: ev.candidate });
        pc.ontrack = (ev) => {
            this.remote.addTrack(ev.track);
            this.onChange({});
        };
        pc.onconnectionstatechange = () => pc === this.pc && this.watch(pc.connectionState);
        this.onChange({ phase: "connecting" });
        return pc;
    }
    watch(state) {
        clearTimeout(this.lostTimer);
        if (state === "connected") {
            this.onChange({ phase: "live" });
            this.tellState();
        } else if (state === "disconnected" || state === "failed") {
            this.onChange({ phase: "lost" });
            // one side only tries again, so the two do not talk over each other
            const again = () => !this.closed && this.sessionId > this.peer && this.offerTo(this.peer);
            this.lostTimer = setTimeout(again, state === "failed" ? 0 : LOST_MS);
        }
    }
    /** Both sound and picture get a place from the start, so the camera can be turned on later without reconnecting. */
    offerTo(peer) {
        this.run(async () => {
            const pc = this.connect(peer);
            pc.addTransceiver(this.audio || "audio", { direction: "sendrecv" });
            pc.addTransceiver(this.video || "video", { direction: "sendrecv" });
            await pc.setLocalDescription();
            this.signal({ type: "offer", sdp: pc.localDescription.sdp });
        });
    }
    receive({ sender, notifications }) {
        if (this.closed) return;
        if (!this.sessionId) return this.early.push({ sender, notifications });
        for (const text of notifications) {
            const message = JSON.parse(text);
            // an earlier page of ours, or another app's message on the same bus
            if (message.to === this.sessionId) this.run(() => this.handle(sender, message));
        }
    }
    async handle(sender, message) {
        if (message.type === "offer") {
            const crossed = this.pc?.signalingState === "have-local-offer" && sender === this.peer;
            if (crossed && this.sessionId > sender) return; // ours stands
            clearTimeout(this.offerTimer);
            const pc = this.connect(sender);
            await pc.setRemoteDescription({ type: "offer", sdp: message.sdp });
            for (const transceiver of pc.getTransceivers()) {
                transceiver.direction = "sendrecv";
                await transceiver.sender.replaceTrack(transceiver.receiver.track.kind === "audio" ? this.audio : this.video);
            }
            await pc.setLocalDescription();
            this.signal({ type: "answer", sdp: pc.localDescription.sdp });
            await this.addWaiting();
        } else if (sender !== this.peer || !this.pc) {
            return;
        } else if (message.type === "answer") {
            if (this.pc.signalingState !== "have-local-offer") return;
            await this.pc.setRemoteDescription({ type: "answer", sdp: message.sdp });
            await this.addWaiting();
        } else if (message.type === "candidate") {
            if (this.pc.remoteDescription) await this.pc.addIceCandidate(message.candidate).catch(() => {});
            else this.candidates.push(message.candidate);
        } else if (message.type === "state") {
            this.onChange({ peerState: { muted: !!message.muted, camera: !!message.camera } });
        }
    }
    async addWaiting() {
        for (const candidate of this.candidates.splice(0)) await this.pc.addIceCandidate(candidate).catch(() => {});
    }
    /** One step at a time: a description must be in place before the next message is handled. */
    run(step) {
        this.work = this.work.then(() => (this.closed ? null : step())).catch((error) => {
            if (!this.closed) console.warn("KachCare call:", error);
        });
    }
    signal(message) {
        this.outgoing.push(JSON.stringify({ to: this.peer, ...message }));
        if (!this.sending) this.flush();
    }
    async flush() {
        this.sending = true;
        while (this.outgoing.length && !this.closed) {
            const messages = this.outgoing.splice(0, 40);
            try {
                await send("POST", `/calls/${this.id}/signal`, { session_id: this.sessionId, messages });
            } catch (error) {
                if (error.status === 0 || error.status >= 500) {
                    this.outgoing.unshift(...messages);
                    await new Promise((done) => setTimeout(done, 1500));
                } else {
                    this.outgoing = [];
                    if (!this.closed) this.onError(error);
                }
            }
        }
        this.sending = false;
    }
    get own() {
        return { muted: !this.audio?.enabled, camera: !!this.video?.enabled };
    }
    tellState() {
        if (this.peer) this.signal({ type: "state", ...this.own });
    }
    async ping() {
        try {
            const call = await send("POST", `/calls/${this.id}/ping`, { session_id: this.sessionId, ...this.own });
            this.meet(call.peer);
        } catch (error) {
            if (error.status && error.status < 500 && !this.closed) this.onError(error);
        }
    }
    setMuted(muted) {
        if (this.audio) this.audio.enabled = !muted;
        this.tellState();
    }
    /** Off really turns the camera off (its light too). `facing`: "user" or "environment". */
    async setCamera(on, facing = "user") {
        const old = this.video;
        if (old) {
            old.stop();
            this.stream.removeTrack(old);
        }
        let track = null;
        try {
            if (on) {
                track = (await navigator.mediaDevices.getUserMedia({ video: { facingMode: facing } })).getVideoTracks()[0];
                if (this.closed) return track.stop();
                this.stream.addTrack(track);
            }
        } finally {
            const place = this.pc?.getTransceivers().find((t) => t.receiver.track.kind === "video");
            await place?.sender.replaceTrack(track);
            this.tellState();
        }
    }
    close() {
        if (this.closed) return;
        this.closed = true;
        this.stopListening();
        this.stopEnded();
        clearInterval(this.timer);
        clearTimeout(this.offerTimer);
        clearTimeout(this.lostTimer);
        this.pc?.close();
        this.stream.getTracks().forEach((track) => track.stop());
    }
}
