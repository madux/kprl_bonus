"""KACH VetCare API, v1.

Only the app's own secure backend layer calls this (never the phone directly):
  header  X-KachVet-Key: <key from KACH VetCare > Configuration > API clients>
That layer signs users in and passes the customer's Odoo id in the URL. Odoo checks the
key, that the customer has accepted data protection, and that every animal, farm and case
belongs to that customer. Only approved products and published content are ever returned.
"""
import base64
import functools
import json
import logging

from odoo import fields, http
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.http import request

_logger = logging.getLogger(__name__)
BASE = "/kach_vet/api/v1"
MAX_LIMIT = 100


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def _response(data, status=200):
    return request.make_response(json.dumps(data, default=str), status=status,
                                 headers=[("Content-Type", "application/json"), ("Cache-Control", "no-store")])


def endpoint(route, methods=("GET",)):
    """Route + key check + JSON errors. The wrapped function gets an env with superuser rights."""
    def deco(func):
        @http.route(route, type="http", auth="public", methods=list(methods), csrf=False, save_session=False)
        @functools.wraps(func)
        def wrapper(self, **kw):
            try:
                key = request.httprequest.headers.get("X-KachVet-Key")
                ip = request.httprequest.remote_addr
                if not request.env["kach_vet.api.client"].sudo()._kach_vet_authenticate(key, ip):
                    raise ApiError(401, "Invalid or missing API key")
                env = request.env(su=True)
                body = {}
                if request.httprequest.method in ("POST", "PUT", "PATCH"):
                    if request.httprequest.mimetype != "application/json":
                        raise ApiError(415, "Send the body as JSON with Content-Type: application/json")
                    raw = request.httprequest.get_data(as_text=True)
                    try:
                        body = json.loads(raw) if raw else {}
                    except ValueError:
                        raise ApiError(400, "Body must be valid JSON")
                    if not isinstance(body, dict):
                        raise ApiError(400, "Body must be a JSON object")
                with env.cr.savepoint():  # a failed call never leaves half its writes behind
                    data = func(self, env, body, **kw)
                return _response(data)
            except ApiError as e:
                return _response({"error": e.message}, e.status)
            except (UserError, ValidationError) as e:
                return _response({"error": str(e.args[0] if e.args else e)}, 422)
            except AccessError:
                return _response({"error": "Not allowed"}, 403)
            except Exception:
                _logger.exception("kach_vet API error on %s", route)
                return _response({"error": "Server error"}, 500)
        return wrapper
    return deco


def _paging(kw):
    try:
        limit = min(int(kw.get("limit", 20)), MAX_LIMIT)
        offset = max(int(kw.get("offset", 0)), 0)
    except ValueError:
        raise ApiError(400, "limit and offset must be numbers")
    return limit, offset


def _ids(value):
    try:
        return [int(x) for x in str(value).split(",") if x.strip()]
    except ValueError:
        raise ApiError(400, "Expected comma-separated ids")


def _date(v):
    return fields.Date.to_string(v) if v else None


def _sel(record, field):
    return dict(record._fields[field]._description_selection(record.env)).get(record[field]) if record[field] else None


def _ref(env, model, value, domain=None):
    """Validate an id sent by the app; returns the id or False."""
    if not value:
        return False
    try:
        rec = env[model].browse(int(value)).exists()
    except (TypeError, ValueError):
        rec = None
    if not rec or (domain and not rec.filtered_domain(domain)):
        raise ApiError(422, "Unknown %s id %s" % (model.split(".")[-1], value))
    return rec.id


VET_PRODUCT = [("kach_vet_is_vet_product", "=", True), ("kach_vet_state", "=", "approved")]


def _customer(env, customer_id, need_consent=True):
    partner = env["res.partner"].browse(customer_id).exists()
    if not partner or not partner.kach_vet_type:
        raise ApiError(404, "Customer not found")
    if need_consent and not partner.kach_vet_consent:
        raise ApiError(403, "Customer has not accepted the data protection agreement")
    return partner


def _own(env, model, rec_id, partner):
    rec = env[model].browse(int(rec_id)).exists() if rec_id else env[model]
    if rec_id and (not rec or rec.partner_id != partner):
        raise ApiError(404, "%s not found" % model.split(".")[-1].capitalize())
    return rec


def _attachments(env, items, res_model, res_id):
    atts = env["ir.attachment"]
    for item in items or []:
        try:
            raw = base64.b64decode(item["data"], validate=True)
        except Exception:
            raise ApiError(400, "Attachment data must be base64")
        if len(raw) > 15 * 1024 * 1024:
            raise ApiError(413, "Attachment larger than 15 MB")
        atts |= atts.create({"name": item.get("name") or "upload", "raw": raw, "mimetype": item.get("mimetype"),
                             "res_model": res_model, "res_id": res_id})
    return atts


def _log(env, event_type, partner=None, **vals):
    env["kach_vet.event"].create(dict(vals, event_type=event_type, partner_id=partner.id if partner else False,
                                      state_id=partner.state_id.id if partner else False))


# ---------------------------------------------------------------------- serializers
def ser_species(s):
    return {"id": s.id, "name": s.name, "code": s.code, "kind": s.kind,
            "breeds": [{"id": b.id, "name": b.name} for b in s.breed_ids]}


def ser_product(p, full=False):
    out = {"id": p.id, "name": p.name, "code": p.default_code or None, "category": p.kach_vet_category,
           "category_label": _sel(p, "kach_vet_category"), "price": p.list_price, "currency": p.currency_id.name,
           "species": [s.code for s in p.kach_vet_species_ids], "indications": p.kach_vet_indications or None,
           "image_url": "/web/image/product.template/%s/image_512" % p.id if p.image_1920 else None}
    if full:
        out.update({
            "ingredients": p.kach_vet_ingredients or None, "dosage": p.kach_vet_dosage or None,
            "precautions": p.kach_vet_precautions or None, "contraindications": p.kach_vet_contraindications or None,
            "withdrawal": p.kach_vet_withdrawal or None, "storage": p.kach_vet_storage or None,
            "technical_info_html": p.kach_vet_technical_info or None,
            "approved_on": p.kach_vet_approved_on,
            "faqs": [{"question": f.question, "answer": f.answer} for f in p.kach_vet_faq_ids],
            "related_articles": [ser_article(a) for a in p.kach_vet_article_ids if a.state == "published"],
        })
    return out


def ser_article(a, full=False):
    out = {"id": a.id, "title": a.name, "type": a.article_type, "type_label": _sel(a, "article_type"),
           "summary": a.summary or None, "species": [s.code for s in a.species_ids],
           "topics": [t.name for t in a.topic_ids], "published_on": a.published_on, "video_url": a.video_url or None}
    if full:
        out.update({"body_html": a.body or None,
                    "products": [ser_product(p) for p in a.product_ids if p.kach_vet_state == "approved"],
                    "files": [{"name": f.name, "url": "/web/content/%s" % f.id} for f in a.attachment_ids]})
    return out


def ser_record(r):
    return {"id": r.id, "type": r.record_type, "type_label": _sel(r, "record_type"), "date": _date(r.date),
            "summary": r.summary, "product_id": r.product_id.id or None, "dose": r.dose or None, "count": r.count,
            "weight": r.weight or None, "condition": r.condition or None, "notes": r.notes or None,
            "next_due": _date(r.next_due_date)}


def ser_animal(a, full=False):
    out = {"id": a.id, "name": a.name, "tag_no": a.tag_no or None, "species_id": a.species_id.id,
           "breed_id": a.breed_id.id or None, "sex": a.sex, "birth_date": _date(a.birth_date), "age": a.age_label,
           "weight": a.weight or None, "status": a.status, "farm_id": a.farm_id.id or None}
    if full:
        out.update({"allergies": a.allergies or None, "care_notes": a.care_notes or None,
                    "records": [ser_record(r) for r in a.record_ids],
                    "recommended_products": [ser_product(p) for p in a.recommended_product_ids]})
    return out


def ser_farm(f, full=False):
    out = {"id": f.id, "name": f.name, "reference": f.code, "species_id": f.species_id.id,
           "breed_id": f.breed_id.id or None, "production_stage": f.production_stage, "age": f.age_label,
           "placement_date": _date(f.placement_date), "placed": f.headcount_initial,
           "headcount": f.headcount_current, "mortality": f.mortality, "mortality_rate": round(f.mortality_rate, 2),
           "avg_weight": f.avg_weight or None, "city": f.city or None, "state": f.state_id.name or None}
    if full:
        out.update({"feed_info": f.feed_info or None, "vaccination_programme": f.vaccination_programme or None,
                    "latitude": f.latitude or None, "longitude": f.longitude or None,
                    "records": [ser_record(r) for r in f.record_ids]})
    return out


def ser_consultation(c, full=False):
    out = {"id": c.id, "reference": c.name, "subject": c.subject, "state": c.state, "state_label": _sel(c, "state"),
           "urgency": c.urgency, "request_type": c.request_type, "animal_id": c.animal_id.id or None,
           "farm_id": c.farm_id.id or None, "professional": c.vet_id.name or None, "created": c.create_date}
    if full:
        out.update({
            "description": c.description, "diagnosis": c.diagnosis or None, "recommendation": c.recommendation or None,
            "follow_up": _date(c.follow_up_date),
            "prescription": [{"product_id": p.product_id.id or None, "description": p.description, "dose": p.dose,
                              "frequency": p.frequency, "duration": p.duration} for p in c.prescription_ids],
            "messages": [{"id": m.id, "from": m.author_kind, "name": m.employee_id.name if m.author_kind == "professional" else None,
                          "body": m.body, "at": m.create_date,
                          "files": [{"name": f.name, "url": "/web/content/%s" % f.id} for f in m.attachment_ids]}
                         for m in c.message_ids],
        })
    return out


class KachVetApi(http.Controller):

    # ------------------------------------------------------------------ catalogue (no customer needed)
    @endpoint(BASE + "/species")
    def species(self, env, body, **kw):
        return {"items": [ser_species(s) for s in env["kach_vet.species"].search([])]}

    @endpoint(BASE + "/topics")
    def topics(self, env, body, **kw):
        return {"items": [{"id": t.id, "name": t.name} for t in env["kach_vet.topic"].search([])]}

    @endpoint(BASE + "/products")
    def products(self, env, body, **kw):
        limit, offset = _paging(kw)
        dom = [("kach_vet_is_vet_product", "=", True), ("kach_vet_state", "=", "approved"), ("sale_ok", "=", True)]
        if kw.get("category"):
            dom.append(("kach_vet_category", "=", kw["category"]))
        if kw.get("species"):
            dom.append(("kach_vet_species_ids.code", "=", kw["species"]))
        if kw.get("q"):
            dom += ["|", "|", ("name", "ilike", kw["q"]), ("kach_vet_indications", "ilike", kw["q"]),
                    ("default_code", "ilike", kw["q"])]
            partner = _customer(env, int(kw["customer"])) if kw.get("customer") else None
            _log(env, "search", partner, query=kw["q"][:200])
        P = env["product.template"]
        return {"total": P.search_count(dom),
                "items": [ser_product(p) for p in P.search(dom, limit=limit, offset=offset, order="name")]}

    @endpoint(BASE + "/products/<int:product_id>")
    def product(self, env, body, product_id, **kw):
        p = env["product.template"].browse(product_id).exists()
        if not p or not p.kach_vet_is_vet_product or p.kach_vet_state != "approved":
            raise ApiError(404, "Product not found")
        partner = _customer(env, int(kw["customer"])) if kw.get("customer") else None
        _log(env, "product_view", partner, product_id=p.id)
        return ser_product(p, full=True)

    @endpoint(BASE + "/articles")
    def articles(self, env, body, **kw):
        limit, offset = _paging(kw)
        dom = [("state", "=", "published")]
        if kw.get("species"):
            dom.append(("species_ids.code", "=", kw["species"]))
        if kw.get("topic"):
            dom.append(("topic_ids", "in", _ids(kw["topic"])))
        if kw.get("type"):
            dom.append(("article_type", "=", kw["type"]))
        if kw.get("product"):
            dom.append(("product_ids", "in", _ids(kw["product"])))
        if kw.get("q"):
            dom += ["|", "|", ("name", "ilike", kw["q"]), ("summary", "ilike", kw["q"]), ("body", "ilike", kw["q"])]
            partner = _customer(env, int(kw["customer"])) if kw.get("customer") else None
            _log(env, "search", partner, query=kw["q"][:200])
        A = env["kach_vet.article"]
        return {"total": A.search_count(dom), "items": [ser_article(a) for a in A.search(dom, limit=limit, offset=offset)]}

    @endpoint(BASE + "/articles/<int:article_id>")
    def article(self, env, body, article_id, **kw):
        a = env["kach_vet.article"].browse(article_id).exists()
        if not a or a.state != "published":
            raise ApiError(404, "Content not found")
        partner = _customer(env, int(kw["customer"])) if kw.get("customer") else None
        _log(env, "article_view", partner, article_id=a.id)
        return ser_article(a, full=True)

    # ------------------------------------------------------------------ customers
    @endpoint(BASE + "/customers", methods=("POST",))
    def register(self, env, body, **kw):
        if body.get("consent") is not True:
            raise ApiError(422, "The data protection agreement must be accepted (consent: true)")
        if not body.get("name") or not (body.get("phone") or body.get("email")):
            raise ApiError(422, "name and a phone or email are required")
        types = dict(env["res.partner"]._fields["kach_vet_type"].selection)
        if body.get("type") not in types:
            raise ApiError(422, "type must be one of %s" % ", ".join(types))
        state = env["res.country.state"]
        if body.get("state"):
            state = state.search(["|", ("code", "=", body["state"]), ("name", "=ilike", body["state"])], limit=1)
        partner = env["res.partner"].create({
            "name": body["name"], "phone": body.get("phone"), "email": body.get("email"),
            "company_name": body.get("business_name"), "city": body.get("city"), "state_id": state.id or False,
            "country_id": state.country_id.id or env.company.country_id.id,
            "kach_vet_type": body["type"], "kach_vet_consent": True, "kach_vet_source": "app",
        })
        _log(env, "register", partner)
        return {"id": partner.id}

    @endpoint(BASE + "/customers/<int:customer_id>")
    def customer(self, env, body, customer_id, **kw):
        p = _customer(env, customer_id)
        return {"id": p.id, "name": p.name, "type": p.kach_vet_type, "phone": p.phone, "email": p.email,
                "city": p.city, "state": p.state_id.name or None, "animals": p.kach_vet_animal_count,
                "farms": p.kach_vet_farm_count, "consultations": p.kach_vet_consultation_count}

    # ------------------------------------------------------------------ animals & farms
    @endpoint(BASE + "/customers/<int:customer_id>/animals", methods=("GET", "POST"))
    def animals(self, env, body, customer_id, **kw):
        p = _customer(env, customer_id)
        if request.httprequest.method == "POST":
            if not body.get("name") or not body.get("species_id"):
                raise ApiError(422, "name and species_id are required")
            farm = _own(env, "kach_vet.farm", body.get("farm_id"), p)
            a = env["kach_vet.animal"].create({
                "name": body["name"], "partner_id": p.id, "species_id": _ref(env, "kach_vet.species", body["species_id"]),
                "breed_id": _ref(env, "kach_vet.breed", body.get("breed_id")), "sex": body.get("sex") or "unknown", "tag_no": body.get("tag_no"),
                "birth_date": body.get("birth_date"), "allergies": body.get("allergies"), "farm_id": farm.id or False,
            })
            if body.get("weight"):
                env["kach_vet.health.record"].create({"record_type": "weight", "animal_id": a.id, "weight": float(body["weight"])})
            return ser_animal(a, full=True)
        return {"items": [ser_animal(a) for a in p.kach_vet_animal_ids]}

    @endpoint(BASE + "/customers/<int:customer_id>/animals/<int:animal_id>")
    def animal(self, env, body, customer_id, animal_id, **kw):
        p = _customer(env, customer_id)
        return ser_animal(_own(env, "kach_vet.animal", animal_id, p), full=True)

    @endpoint(BASE + "/customers/<int:customer_id>/farms", methods=("GET", "POST"))
    def farms(self, env, body, customer_id, **kw):
        p = _customer(env, customer_id)
        if request.httprequest.method == "POST":
            if not body.get("name") or not body.get("species_id"):
                raise ApiError(422, "name and species_id are required")
            f = env["kach_vet.farm"].create({
                "name": body["name"], "partner_id": p.id, "species_id": _ref(env, "kach_vet.species", body["species_id"]),
                "breed_id": _ref(env, "kach_vet.breed", body.get("breed_id")), "production_stage": body.get("production_stage"),
                "placement_date": body.get("placement_date"), "headcount_initial": int(body.get("placed") or 0),
                "city": body.get("city"), "state_id": p.state_id.id, "feed_info": body.get("feed_info"),
                "latitude": body.get("latitude") or 0.0, "longitude": body.get("longitude") or 0.0,
            })
            return ser_farm(f, full=True)
        return {"items": [ser_farm(f) for f in p.kach_vet_farm_ids]}

    @endpoint(BASE + "/customers/<int:customer_id>/farms/<int:farm_id>")
    def farm(self, env, body, customer_id, farm_id, **kw):
        p = _customer(env, customer_id)
        return ser_farm(_own(env, "kach_vet.farm", farm_id, p), full=True)

    @endpoint(BASE + "/customers/<int:customer_id>/records", methods=("POST",))
    def add_record(self, env, body, customer_id, **kw):
        """Customer-entered records: vaccinations given, weights, mortality, deworming…"""
        p = _customer(env, customer_id)
        allowed = ("vaccination", "deworming", "medication", "weight", "mortality", "disease", "note")
        if body.get("type") not in allowed:
            raise ApiError(422, "type must be one of %s" % ", ".join(allowed))
        animal = _own(env, "kach_vet.animal", body.get("animal_id"), p)
        farm = _own(env, "kach_vet.farm", body.get("farm_id"), p)
        if not animal and not farm:
            raise ApiError(422, "animal_id or farm_id is required")
        r = env["kach_vet.health.record"].create({
            "record_type": body["type"], "animal_id": animal.id or False, "farm_id": farm.id if not animal else False,
            "date": body.get("date") or fields.Date.today(), "product_id": _ref(env, "product.template", body.get("product_id"), VET_PRODUCT),
            "dose": body.get("dose"), "count": int(body.get("count") or 0), "weight": float(body.get("weight") or 0),
            "condition": body.get("condition"), "notes": body.get("notes"), "next_due_date": body.get("next_due"),
        })
        atts = _attachments(env, body.get("attachments"), r._name, r.id)
        if atts:
            r.attachment_ids = [(6, 0, atts.ids)]
        return ser_record(r)

    # ------------------------------------------------------------------ Ask a Vet
    @endpoint(BASE + "/customers/<int:customer_id>/consultations", methods=("GET", "POST"))
    def consultations(self, env, body, customer_id, **kw):
        p = _customer(env, customer_id)
        C = env["kach_vet.consultation"]
        if request.httprequest.method == "POST":
            if not body.get("subject") or not body.get("description"):
                raise ApiError(422, "subject and description are required")
            animal = _own(env, "kach_vet.animal", body.get("animal_id"), p)
            farm = _own(env, "kach_vet.farm", body.get("farm_id"), p)
            c = C.create({
                "partner_id": p.id, "subject": body["subject"][:200], "description": body["description"],
                "animal_id": animal.id or False, "farm_id": farm.id or False,
                "urgency": body.get("urgency") if body.get("urgency") in ("normal", "urgent", "emergency") else "normal",
                "request_type": "technical" if body.get("request_type") == "technical" else "vet",
                "channel": body.get("channel") if body.get("channel") in ("chat", "voice", "video") else "chat",
                "product_id": _ref(env, "product.template", body.get("product_id"), VET_PRODUCT), "source": "ai_escalation" if body.get("from_ai") else "app",
            })
            atts = _attachments(env, body.get("attachments"), c._name, c.id)
            if atts:
                c.attachment_ids = [(6, 0, atts.ids)]
            _log(env, "consultation", p, product_id=c.product_id.id, species_id=c.species_id.id)
            return ser_consultation(c, full=True)
        return {"items": [ser_consultation(c) for c in C.search([("partner_id", "=", p.id)])]}

    @endpoint(BASE + "/customers/<int:customer_id>/consultations/<int:consultation_id>")
    def consultation(self, env, body, customer_id, consultation_id, **kw):
        p = _customer(env, customer_id)
        return ser_consultation(_own(env, "kach_vet.consultation", consultation_id, p), full=True)

    @endpoint(BASE + "/customers/<int:customer_id>/consultations/<int:consultation_id>/messages", methods=("POST",))
    def message(self, env, body, customer_id, consultation_id, **kw):
        p = _customer(env, customer_id)
        c = _own(env, "kach_vet.consultation", consultation_id, p)
        if c.state in ("done", "cancelled"):
            raise ApiError(409, "This consultation is closed")
        if not (body.get("body") or "").strip():
            raise ApiError(422, "body is required")
        atts = _attachments(env, body.get("attachments"), c._name, c.id)
        c._kach_vet_customer_message(body["body"].strip(), atts)
        return ser_consultation(c, full=True)

    # ------------------------------------------------------------------ reminders & notifications
    @endpoint(BASE + "/customers/<int:customer_id>/reminders")
    def reminders(self, env, body, customer_id, **kw):
        p = _customer(env, customer_id)
        rems = env["kach_vet.reminder"].search([("partner_id", "=", p.id), ("state", "in", ("scheduled", "sent"))])
        return {"items": [{"id": r.id, "title": r.name, "type": r.reminder_type, "due": _date(r.due_date),
                           "overdue": r.overdue, "animal_id": r.animal_id.id or None, "farm_id": r.farm_id.id or None,
                           "product_id": r.product_id.id or None} for r in rems]}

    @endpoint(BASE + "/customers/<int:customer_id>/reminders/<int:reminder_id>/done", methods=("POST",))
    def reminder_done(self, env, body, customer_id, reminder_id, **kw):
        p = _customer(env, customer_id)
        _own(env, "kach_vet.reminder", reminder_id, p).action_done()
        return {"ok": True}

    @endpoint(BASE + "/customers/<int:customer_id>/notifications")
    def notifications(self, env, body, customer_id, **kw):
        p = _customer(env, customer_id)
        limit, offset = _paging(kw)
        N = env["kach_vet.notification"]
        dom = [("partner_id", "=", p.id)]
        return {"unread": N.search_count(dom + [("is_read", "=", False)]),
                "items": [{"id": n.id, "title": n.title, "body": n.body, "type": n.notification_type,
                           "read": n.is_read, "at": n.create_date, "model": n.res_model, "record_id": n.res_id}
                          for n in N.search(dom, limit=limit, offset=offset)]}

    @endpoint(BASE + "/customers/<int:customer_id>/notifications/read", methods=("POST",))
    def notifications_read(self, env, body, customer_id, **kw):
        p = _customer(env, customer_id)
        dom = [("partner_id", "=", p.id)]
        if body.get("ids"):
            dom.append(("id", "in", [int(i) for i in body["ids"]]))
        env["kach_vet.notification"].search(dom).action_mark_read()
        return {"ok": True}

    # ------------------------------------------------------------------ analytics
    @endpoint(BASE + "/events", methods=("POST",))
    def events(self, env, body, **kw):
        allowed = ("app_open", "search", "question")
        if body.get("type") not in allowed:
            raise ApiError(422, "type must be one of %s" % ", ".join(allowed))
        partner = _customer(env, int(body["customer_id"])) if body.get("customer_id") else None
        _log(env, body["type"], partner, query=(body.get("query") or "")[:200] or False,
             species_id=_ref(env, "kach_vet.species", body.get("species_id")), platform=(body.get("platform") or "")[:30] or False)
        return {"ok": True}
