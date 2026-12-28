"""Product Centre (plan S17, S18). Public and read-only, apart from saved items and views logged."""
from datetime import timedelta

from odoo import fields, http
from odoo.http import request

from ..models.kach_vet_catalog import FORMS
from ..models.kach_vet_product import CATEGORIES, WITHDRAWN_DAYS
from .base import api_route, invalid, not_found, paging
from .shop import shop_offer

VIEW_WINDOW = 30
MAX_LOGGED_QUERY = 80


def _products():
    # sudo: only approved snapshots of published products are ever serialised from here
    return request.env["product.template"].sudo()


def _partner():
    user = request.env.user
    return None if user._is_public() else user.partner_id


def _event(kind, **values):
    partner = _partner()
    if partner and not partner.sudo()._kach_vet_consented("analytics"):
        return  # plan: usage events only with analytics consent; visitors are counted without identity
    # sudo: the app's usage log
    request.env["kach_vet.event"].sudo().create(dict(
        values, event_type=kind, partner_id=partner.id if partner else False,
        state_id=partner.state_id.id if partner else False, platform="web"))


def _image(version, kind="product-image"):
    if not version.with_context(bin_size=True).image:
        return None
    return "/app/%s/%s" % (kind, version.id)


def _price_kobo(product):
    """"From" price for the caller, when the product is sold in the app."""
    offer = shop_offer(product)
    return min(v["price_kobo"] for v in offer["variants"]) if offer else None


def ser_card(product):
    version = product.kach_vet_version_id
    indications = (version.data.get("indications") or "").strip().splitlines()
    return {"id": product.id, "name": version.name, "category": version.category,
            "category_label": dict(CATEGORIES).get(version.category), "image_url": _image(version),
            "species": [s.name for s in version.species_ids], "used_for": indications[0][:120] if indications else None,
            "price_kobo": _price_kobo(product)}


def _most_viewed(ids):
    """`ids` ordered by views in the last month, then as given."""
    since = fields.Datetime.now() - timedelta(days=VIEW_WINDOW)
    counts = {p.id: n for p, n in request.env["kach_vet.event"].sudo()._read_group(
        [("event_type", "=", "product_view"), ("product_id", "in", ids), ("create_date", ">=", since)],
        ["product_id"], ["__count"])}
    return sorted(ids, key=lambda i: -counts.get(i, 0))


class KachVetProductsApi(http.Controller):

    @api_route("/products", auth="public", rate=(240, 60))
    def products(self, body, **params):
        limit, offset = paging(params)
        Product = _products()
        domain = Product._kach_vet_published_domain()
        if params.get("category") in dict(CATEGORIES):
            domain.append(("kach_vet_version_id.category", "=", params["category"]))
        if params.get("form") in dict(FORMS):
            domain.append(("kach_vet_version_id.form", "=", params["form"]))
        species = int(params["species"]) if str(params.get("species") or "").isdigit() else 0
        if species:
            domain.append(("kach_vet_version_id.species_ids", "in", [species]))
        if params.get("saved"):
            partner = _partner()
            saved = request.env["kach_vet.saved"].sudo().search([("partner_id", "=", partner.id)]) if partner else None
            domain.append(("id", "in", saved.product_id.ids if saved else []))
        query = " ".join(str(params.get("q") or "").lower().split())[:MAX_LOGGED_QUERY]
        if query:
            versions = request.env["kach_vet.product.version"].sudo()._kach_vet_search_ids(query)
            found = Product.search(domain + [("kach_vet_version_id", "in", versions)])
            by_version = {p.kach_vet_version_id.id: p.id for p in found}
            ids = [by_version[v] for v in versions if v in by_version]
        else:
            ids = Product.search(domain, order="name").ids
        if params.get("sort") == "viewed":
            ids = _most_viewed(ids)
        elif query and params.get("sort") == "az":
            ids = Product.search([("id", "in", ids)], order="name").ids
        if query and len(query) >= 2 and not offset:
            _event("search", query=query, result_count=len(ids), species_id=species)
        items = [ser_card(p) for p in Product.browse(ids[offset:offset + limit])]
        more = len(ids) > offset + limit
        return {"items": items, "next_cursor": str(offset + limit) if more else None, "has_more": more,
                "categories": [{"id": k, "label": v} for k, v in CATEGORIES], "forms": [{"id": k, "label": v} for k, v in FORMS]}

    @api_route("/products/<int:product_id>", auth="public", rate=(240, 60))
    def product(self, body, product_id, **params):
        product = _products().search([("id", "=", product_id), ("kach_vet_is_vet_product", "=", True),
                                      ("kach_vet_version_id", "!=", False)])
        if not product:
            raise not_found()
        version = product.kach_vet_version_id
        if product.kach_vet_state == "retired" or not product.active:
            since = product.kach_vet_withdrawn_on or product.write_date.date()
            if since < fields.Date.today() - timedelta(days=WITHDRAWN_DAYS):
                raise not_found()
            return {"id": product.id, "name": version.name, "withdrawn": True}
        partner = _partner()
        _event("product_view", product_id=product.id)
        data = dict(version.data, **ser_card(product))
        data["shop"] = shop_offer(product)
        Article = request.env["kach_vet.article"].sudo()
        articles = Article.search(Article._kach_vet_published_domain() + [("version_id.product_ids", "in", [product.id])]
                                  ).sorted(lambda a: a.version_id.article_type != "disease")  # disease guides first
        gallery = [_image(version)] if _image(version) else []
        gallery += ["/app/product-photo/%s/%s" % (version.id, a.id) for a in version.gallery_ids]
        leaflet = version.with_context(bin_size=True).leaflet
        data.update({
            "species_ids": version.species_ids.ids, "gallery": gallery, "version": version.version,
            "approved_on": version.approved_on.date() if version.approved_on else None,
            "leaflet": {"url": "/app/product-leaflet/%s" % version.id, "size": leaflet.decode() if isinstance(leaflet, bytes) else leaflet}
            if leaflet else None,
            "food": any(s.code not in ("dog", "cat") for s in version.species_ids),
            "articles": [{"id": a.id, "name": a.version_id.name} for a in articles[:4]],
            "saved": bool(partner and request.env["kach_vet.saved"].sudo().search_count(
                [("partner_id", "=", partner.id), ("product_id", "=", product.id)])),
        })
        return data

    @api_route("/me/saved", methods=("POST", "DELETE"))
    def saved(self, body, **params):
        field = "article_id" if "article_id" in body else "product_id"
        wanted = body.get(field)
        Model = request.env["kach_vet.article"].sudo() if field == "article_id" else _products()
        record = Model.search(Model._kach_vet_published_domain() + [("id", "=", wanted if isinstance(wanted, int) else 0)])
        if not record:
            raise invalid({field: "This is not available."})
        partner = request.env.user.partner_id
        Saved = request.env["kach_vet.saved"].sudo()  # sudo: rows are always the caller's own
        existing = Saved.search([("partner_id", "=", partner.id), (field, "=", record.id)])
        if request.httprequest.method == "DELETE":
            existing.unlink()
            return {"saved": False}
        if not existing:
            Saved.create({"partner_id": partner.id, field: record.id})
        return {"saved": True}

    @api_route("/distributors", auth="public")
    def distributors(self, body, **params):
        partner = _partner()
        state = int(params["state"]) if str(params.get("state") or "").isdigit() else (partner.state_id.id if partner else 0)
        # sudo: only partners KPRL staff marked as public distributors, and only contact fields
        Partner = request.env["res.partner"].sudo()
        listed = Partner.search([("kach_vet_listed", "=", True)], order="name")
        here = listed.filtered(lambda p: p.state_id.id == state) if state else listed
        return {"state_id": state or None,
                "states": [{"id": s.id, "name": s.name} for s in listed.state_id.sorted("name")],
                "items": [{"id": p.id, "name": p.name, "phone": p.phone or p.mobile or None,
                           "address": ", ".join(x for x in (p.street, p.city, p.state_id.name) if x) or None} for p in here]}


class KachVetProductFiles(http.Controller):
    """Images and leaflets of approved, visible versions. Public, like the product pages."""

    def _version(self, version_id):
        version = request.env["kach_vet.product.version"].sudo().browse(version_id).exists()
        product = version.product_id
        if not version or product.kach_vet_version_id != version or product.kach_vet_state == "retired" or not product.active:
            raise request.not_found()
        return version

    def _send(self, record, field, filename=None, download=False):
        stream = request.env["ir.binary"].sudo()._get_stream_from(record, field, filename=filename)
        return stream.get_response(as_attachment=download)

    @http.route("/app/product-image/<int:version_id>", type="http", auth="public", methods=["GET"])
    def image(self, version_id):
        return self._send(self._version(version_id), "image")

    @http.route("/app/product-photo/<int:version_id>/<int:attachment_id>", type="http", auth="public", methods=["GET"])
    def photo(self, version_id, attachment_id):
        attachment = self._version(version_id).gallery_ids.filtered(lambda a: a.id == attachment_id)
        if not attachment or not (attachment.mimetype or "").startswith("image/"):
            raise request.not_found()
        return self._send(attachment, "raw")

    @http.route("/app/product-leaflet/<int:version_id>", type="http", auth="public", methods=["GET"])
    def leaflet(self, version_id):
        version = self._version(version_id)
        return self._send(version, "leaflet", filename=version.leaflet_name or "leaflet.pdf", download=True)
