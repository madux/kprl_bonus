/** @odoo-module **/
// The only place the web app talks to /api/v1.
import { session } from "@web/session";
import { _t } from "@web/core/l10n/translation";

export class ApiError extends Error {
    constructor(status, payload = {}) {
        super(payload.message || _t("Something went wrong."));
        this.status = status;
        this.code = payload.code || "server_error";
        this.fields = payload.fields || {};
        this.requestId = payload.request_id;
    }
}

let layer = null;
/** The offline layer (core/outbox.js) wraps reads and writes. */
export function setOfflineLayer(value) {
    layer = value;
}

let csrf = (session.kach_vet && session.kach_vet.csrf) || odoo.csrf_token;
let onSignedOut = () => {};

/** The latest request references, for "Report a problem". */
export const recentRequests = [];

export function setSignedOutHandler(handler) {
    onSignedOut = handler;
}

export async function send(method, path, body, idempotencyKey, retried = false) {
    const headers = { Accept: "application/json" };
    if (method !== "GET") {
        headers["X-CSRF-Token"] = csrf;
        if (idempotencyKey) headers["Idempotency-Key"] = idempotencyKey;
    }
    const isForm = body instanceof FormData;
    if (body && !isForm) headers["Content-Type"] = "application/json";
    let response;
    try {
        response = await fetch("/api/v1" + path, {
            method, headers, credentials: "same-origin",
            body: body ? (isForm ? body : JSON.stringify(body)) : undefined,
        });
    } catch {
        throw new ApiError(0, { code: "offline", message: _t("You're offline. Check your connection and try again.") });
    }
    let payload = {};
    try {
        payload = await response.json();
    } catch {
        throw new ApiError(response.status);
    }
    // The page's token goes stale when the session changes underneath it (expiry, signing in
    // elsewhere). Refused writes changed nothing, so fetch a new token and try once more.
    if (response.status === 403 && method !== "GET" && !retried && payload.error && payload.error.code === "forbidden") {
        const me = await send("GET", "/me");
        csrf = me.csrf;
        return send(method, path, body, idempotencyKey, true);
    }
    const reference = (payload.meta || payload.error || {}).request_id;
    if (reference) recentRequests.splice(0, recentRequests.length, reference, ...recentRequests.slice(0, 4));
    if (!response.ok) {
        if (response.status === 401 && payload.error && payload.error.code !== "unauthenticated_login") onSignedOut(path);
        throw new ApiError(response.status, payload.error);
    }
    // Signing in or out changes the session, so the token changes with it.
    if (payload.data && payload.data.csrf) csrf = payload.data.csrf;
    return payload.data;
}

/** A file upload that reports progress (fetch cannot). `onProgress` gets 0-1. */
function uploadFile(path, file, onProgress, retried = false) {
    return new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open("POST", "/api/v1" + path);
        xhr.setRequestHeader("Accept", "application/json");
        xhr.setRequestHeader("X-CSRF-Token", csrf);
        xhr.upload.onprogress = (ev) => ev.lengthComputable && onProgress(ev.loaded / ev.total);
        xhr.onerror = () => reject(new ApiError(0, { code: "offline", message: _t("You're offline. Check your connection and try again.") }));
        xhr.onload = async () => {
            let payload = {};
            try {
                payload = JSON.parse(xhr.responseText);
            } catch {
                return reject(new ApiError(xhr.status));
            }
            if (xhr.status === 403 && !retried && payload.error && payload.error.code === "forbidden") {
                try {
                    csrf = (await send("GET", "/me")).csrf;
                    return resolve(await uploadFile(path, file, onProgress, true));
                } catch (error) {
                    return reject(error);
                }
            }
            if (xhr.status >= 300) return reject(new ApiError(xhr.status, payload.error));
            resolve(payload.data);
        };
        const form = new FormData();
        form.append("file", file, file.name);
        xhr.send(form);
    });
}

const newKey = () => (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()));

function write(method, path, body, key) {
    const sender = () => send(method, path, body, key);
    return layer ? layer.write(method, path, body, key, sender) : sender();
}

export const api = {
    upload: uploadFile,
    get: (path) => (layer ? layer.read(path, () => send("GET", path)) : send("GET", path)),
    post: (path, body = {}, key = newKey()) => write("POST", path, body, key),
    patch: (path, body) => write("PATCH", path, body, newKey()),
    delete: (path, body) => send("DELETE", path, body),
};
