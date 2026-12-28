/** @odoo-module **/
// Articles kept on the device for reading without a connection (plan S20 "Save for offline").
const CACHE = "kach_vet_articles_v1";
const key = (id) => `/api/v1/articles/${id}`;
const supported = "caches" in window;

async function open() {
    return supported ? caches.open(CACHE) : null;
}

export const offline = {
    supported,
    async get(id) {
        const hit = await (await open())?.match(key(id));
        return hit ? hit.json() : null;
    },
    /** Keeps the article and its cover picture. */
    async put(article) {
        const cache = await open();
        if (!cache) return;
        await cache.put(key(article.id), new Response(JSON.stringify(article), { headers: { "Content-Type": "application/json" } }));
        if (article.image_url) await cache.add(article.image_url).catch(() => {});
    },
    async remove(id) {
        await (await open())?.delete(key(id));
    },
    async list() {
        const cache = await open();
        if (!cache) return [];
        const keys = (await cache.keys()).filter((r) => new URL(r.url).pathname.startsWith("/api/v1/articles/"));
        return Promise.all(keys.map(async (r) => (await cache.match(r)).json()));
    },
};
