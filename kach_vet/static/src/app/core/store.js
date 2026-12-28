/** @odoo-module **/
// What the app keeps on the device: the answers it last received and the changes still to send.
const DB = "kach_vet_db";
const OWNER_KEY = "kach_vet_owner";
const MAX_ANSWERS = 500;
let opening = null;

function open() {
    opening ||= new Promise((resolve) => {
        if (!window.indexedDB) return resolve(null);
        const request = indexedDB.open(DB, 1);
        request.onupgradeneeded = () => {
            request.result.createObjectStore("answers", { keyPath: "path" });
            request.result.createObjectStore("outbox", { keyPath: "id", autoIncrement: true });
        };
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => resolve(null); // private browsing: the app works online only
    });
    return opening;
}

async function run(name, mode, action) {
    const db = await open();
    if (!db) return undefined;
    return new Promise((resolve, reject) => {
        const transaction = db.transaction(name, mode);
        const request = action(transaction.objectStore(name));
        transaction.oncomplete = () => resolve(request && request.result);
        transaction.onerror = transaction.onabort = () => reject(transaction.error);
    });
}

export const store = {
    async answer(path) {
        return (await run("answers", "readonly", (s) => s.get(path)))?.data;
    },
    async keep(path, data) {
        try {
            await run("answers", "readwrite", (s) => s.put({ path, data, at: Date.now() }));
            const all = (await run("answers", "readonly", (s) => s.getAll())) || [];
            const extra = all.sort((a, b) => a.at - b.at).slice(0, Math.max(0, all.length - MAX_ANSWERS));
            for (const row of extra) await run("answers", "readwrite", (s) => s.delete(row.path));
        } catch {
            // no room left: the app keeps working, this answer is just not available offline
        }
    },
    forget: (path) => run("answers", "readwrite", (s) => s.delete(path)),
    queue: async () => (await run("outbox", "readonly", (s) => s.getAll())) || [],
    add: (item) => run("outbox", "readwrite", (s) => s.add(item)),
    put: (item) => run("outbox", "readwrite", (s) => s.put(item)),
    remove: (id) => run("outbox", "readwrite", (s) => s.delete(id)),
    async clear() {
        await run("answers", "readwrite", (s) => s.clear());
        await run("outbox", "readwrite", (s) => s.clear());
        localStorage.removeItem(OWNER_KEY);
        localStorage.removeItem("kach_vet_synced_at");
    },
    /** Another account on this device must never see the last one's records. */
    async own(userId) {
        const owner = localStorage.getItem(OWNER_KEY);
        if (owner && owner !== String(userId)) await this.clear();
        localStorage.setItem(OWNER_KEY, String(userId));
    },
};
