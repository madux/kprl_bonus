"""Serves the web app: the HTML shell for every /app path, the PWA manifest and service worker."""
import json
import re

from markupsafe import Markup

from odoo import http
from odoo.addons.bus.websocket import WebsocketConnectionHandler
from odoo.http import request
from odoo.tools.misc import file_path

from .auth import session_payload

THEME = "#2563eb"


class AppController(http.Controller):

    @http.route(["/app", "/app/<path:path>"], type="http", auth="public", methods=["GET"], sitemap=False)
    def shell(self, path=""):
        session = {"db": request.db, "kach_vet": session_payload(),
                   "kach_vet_ws": WebsocketConnectionHandler._VERSION}
        return request.render("kach_vet.app_shell", {
            "preview": self._preview(path),
            # Markup stops QWeb escaping the quotes; "<" is escaped so no value can close the script tag.
            "session_json": Markup(json.dumps(session).replace("<", "\\u003c")),
        }, headers=[("X-Frame-Options", "DENY"), ("Cache-Control", "no-store")])

    def _preview(self, path):
        """Title, description and picture of a product page, for WhatsApp and search engines.

        Only what the public product API already shows: the approved, published snapshot.
        """
        found = re.match(r"learn/a/(\d+)(?:-|/?$)", path)
        if found:
            return self._article_preview(path, int(found[1]))
        found = re.match(r"products/(\d+)(?:-|/?$)", path)
        if not found:
            return None
        Product = request.env["product.template"].sudo()  # sudo: published, public content only
        product = Product.search(Product._kach_vet_published_domain() + [("id", "=", int(found[1]))])
        version = product.kach_vet_version_id
        if not version:
            return None
        root = request.httprequest.url_root.rstrip("/")
        text = " ".join((version.data.get("indications") or "").split())
        return {
            "title": "%s · KachCare" % version.name,
            "description": text[:157] + "…" if len(text) > 158 else text,
            "image": "%s/app/product-image/%s" % (root, version.id) if version.image else False,
            "url": "%s/app/%s" % (root, path),
        }

    def _article_preview(self, path, article_id):
        Article = request.env["kach_vet.article"].sudo()  # sudo: published, public content only
        version = Article.search(Article._kach_vet_published_domain() + [("id", "=", article_id)]).version_id
        if not version:
            return None
        root = request.httprequest.url_root.rstrip("/")
        return {
            "title": "%s · KachCare" % version.name,
            "description": " ".join((version.summary or "").split()),
            "image": "%s/app/article-image/%s" % (root, version.id) if version.image else False,
            "url": "%s/app/%s" % (root, path),
        }

    @http.route("/app/offline-shell", type="http", auth="public", methods=["GET"], sitemap=False)
    def offline_shell(self):
        """The page the service worker keeps for reading saved content offline. It names nobody."""
        session = {"db": request.db, "kach_vet": {"user": None, "offline_shell": True}, "kach_vet_ws": WebsocketConnectionHandler._VERSION}
        return request.render("kach_vet.app_shell", {
            "preview": None, "session_json": Markup(json.dumps(session).replace("<", "\\u003c"))})

    @http.route("/app/manifest.webmanifest", type="http", auth="public", methods=["GET"])
    def manifest(self):
        data = {
            "name": "KachCare", "short_name": "KachCare", "start_url": "/app", "scope": "/app",
            "display": "standalone", "theme_color": THEME, "background_color": "#000000",
            "icons": [{"src": "/kach_vet/static/description/icon.png", "sizes": size, "type": "image/png"}
                      for size in ("192x192", "512x512")],
        }
        return request.make_response(json.dumps(data), headers=[("Content-Type", "application/manifest+json")])

    @http.route("/app/sw.js", type="http", auth="public", methods=["GET"])
    def service_worker(self):
        with open(file_path("kach_vet/static/src/app/service_worker.js"), "rb") as handle:
            body = handle.read()
        return request.make_response(body, headers=[("Content-Type", "text/javascript"),
                                                    ("Service-Worker-Allowed", "/app"),
                                                    ("Cache-Control", "no-cache")])
