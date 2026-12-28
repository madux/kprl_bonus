"""Ask a Vet (plan S21-S23). Every case is looked up by its owner first; then sudo() does the work."""
from odoo import fields, http
from odoo.http import request

from ..models.kach_vet_consultation import CATEGORY, MESSAGE_LENGTH, ONSET, OPEN, OUTCOMES, STATES, URGENCY
from .base import ApiError, api_route, check_rate, invalid, not_found, page, paging, signed_in_file
from .farms import LOG, _farm, _need, _unit
from .products import ser_card as ser_product_card
from .validators import Form

# type is read from the file's first bytes; limits are the plan's (MB)
MAGIC = ((b"\xff\xd8\xff", "image/jpeg", 10), (b"\x89PNG\r\n", "image/png", 10), (b"%PDF-", "application/pdf", 15),
         (b"\x1a\x45\xdf\xa3", "video/webm", 50))
MAX_PHOTOS, MAX_VIDEOS, MAX_FILES = 10, 2, 16
DRAFT_TEXT = {"subject": 120, "description": MESSAGE_LENGTH}


def _partner():
    return request.env.user.partner_id


def _case(case_id, states=None):
    # sudo after filtering to the caller's own cases
    case = request.env["kach_vet.consultation"].sudo().search([("id", "=", case_id), ("partner_id", "=", _partner().id)])
    if not case:
        raise not_found()
    if states and case.state not in states:
        raise ApiError(409, "conflict", "This request has changed. Reload to see the latest.")
    return case


def _allowed():
    if _partner().kach_vet_vet_suspended:
        raise ApiError(403, "forbidden", "Ask a Vet is not available on this account. Contact KPRL support.")


def ser_file(attachment):
    return {"id": attachment.id, "name": attachment.name, "mimetype": attachment.mimetype, "size": attachment.file_size,
            "url": "/app/case-file/%s" % attachment.id}


def _about(case):
    for field, kind in (("animal_id", "animal"), ("unit_id", "unit"), ("farm_id", "farm")):
        record = case[field]
        if record:
            return {"kind": kind, "id": record.id, "name": record.name, "species_id": case.species_id.id or None,
                    "species": case.species_id.name or None}
    return None


def _visible_messages(case):
    return case.message_ids.filtered(lambda m: not m.is_internal and not m.hidden)


def ser_card(case):
    messages = _visible_messages(case)
    last = messages[-1:] if messages else messages
    unread = messages.filtered(lambda m: m.author_kind == "professional"
                               and (not case.customer_seen_on or m.create_date > case.customer_seen_on))
    return {"id": case.id, "reference": None if case.state == "draft" else case.name,
            "subject": case.subject or None, "about": _about(case), "state": case.state,
            "state_label": dict(STATES)[case.state], "urgency": case.urgency,
            "preview": last.body[:100] if last else None, "time": last.create_date if last else case.write_date,
            "unread": bool(unread)}


def read_upload():
    """(name, bytes, mimetype) of the uploaded file, its type checked by the first bytes."""
    upload = request.httprequest.files.get("file")
    if not upload:
        raise invalid({"file": "Choose a file."})
    raw = upload.read(51 * 1024 * 1024)
    found = next(((mime, mb) for magic, mime, mb in MAGIC if raw.startswith(magic)), None)
    if not found and raw[4:8] == b"ftyp":  # MP4 and QuickTime share this box
        found = ("video/quicktime" if raw[8:10] == b"qt" else "video/mp4", 50)
    if not found:
        raise ApiError(415, "validation_error", "Use a photo (JPEG or PNG), a video (MP4, MOV or WebM) or a PDF.")
    mimetype, megabytes = found
    if len(raw) > megabytes * 1024 * 1024:
        raise ApiError(413, "file_too_large", "The limit is %s MB." % megabytes)
    return (upload.filename or "file").replace("\\", "/").split("/")[-1][-100:], raw, mimetype


def _message(message):
    employee = message.employee_id
    return {
        "id": message.id, "client_uuid": message.client_uuid or None, "author": message.author_kind,
        "name": employee.name if employee else None, "body": message.body, "date": message.create_date,
        "read": bool(message.read_at), "files": [ser_file(a) for a in message.attachment_ids],
        "recommendation": [{"id": p.id, "product_id": p.product_id.id or None, "product": p.product_id.name or None,
                            "category": p.product_id.kach_vet_category or None, "description": p.description,
                            "dose": p.dose or None, "frequency": p.frequency or None, "duration": p.duration or None}
                           for p in message.prescription_ids],
        "product": ser_product_card(message.product_id) if message.product_id.kach_vet_version_id else None,
    }


def ser_case(case):
    vet = case.vet_id
    data = dict(ser_card(case),
                category=case.category or None, category_label=dict(CATEGORY).get(case.category),
                description=case.description or None, symptom_ids=case.symptom_ids.ids,
                symptoms=case.symptom_ids.mapped("name"), onset=case.onset or None,
                affected_count=case.affected_count or None, dead_count=case.dead_count or None,
                product=case.product_id.name or None, consent_history=case.consent_history,
                submitted_on=case.submitted_on or None, reply_due=case.sla_due_at or None,
                first_reply_on=case.first_reply_on or None,
                professional={"name": vet.name, "title": vet.job_title or dict(vet._fields["kach_vet_role"].selection).get(vet.kach_vet_role),
                              "verified": vet.kach_vet_vcn_verified,
                              "photo_url": "/app/vet-photo/%s" % case.id if vet.with_context(bin_size=True).image_128 else None} if vet else None,
                messages=[_message(m) for m in _visible_messages(case)],
                outcome={"summary": case.outcome_summary, "category": dict(OUTCOMES).get(case.outcome_category),
                         "date": case.resolved_on} if case.state in ("resolved", "closed") and case.outcome_summary else None,
                rating=case.rating or None, can_call=case._kach_vet_can_call(), from_assistant=bool(case.ai_chat_id), can_reopen=case._kach_vet_can_reopen())
    # files already sent with a message are shown there
    data["files"] = [ser_file(a) for a in case.attachment_ids - case.message_ids.attachment_ids]
    return data


def _subjects():
    animals = request.env["kach_vet.animal"].search([("partner_id", "=", _partner().id), ("status", "=", "active")])
    shared = ["|", ("farm_id.partner_id", "=", _partner().id), ("farm_id.member_partner_ids", "in", _partner().id)]
    units = request.env["kach_vet.unit"].search([("status", "=", "active")] + shared)
    farms = request.env["kach_vet.farm"].search(["|", ("partner_id", "=", _partner().id), ("member_partner_ids", "in", _partner().id)])
    return {"animal": animals, "unit": units, "farm": farms}


def _subject_values(body):
    """{'subject_kind': 'animal'|'unit'|'farm'|'none', 'subject_id': n} -> the three links."""
    kind, record_id = body.get("subject_kind"), body.get("subject_id")
    vals = {"animal_id": False, "unit_id": False, "farm_id": False}
    record_id = record_id if isinstance(record_id, int) else 0
    if kind == "animal":
        animal = request.env["kach_vet.animal"].search([("id", "=", record_id), ("partner_id", "=", _partner().id)])
        if not animal:
            raise not_found()
        vals["animal_id"] = animal.id
    elif kind == "unit":
        unit = _unit(record_id)
        _need(unit.farm_id, LOG)
        vals.update(unit_id=unit.id, farm_id=unit.farm_id.id)
    elif kind == "farm":
        farm = _farm(record_id)
        _need(farm, LOG)
        vals["farm_id"] = farm.id
    elif kind != "none":
        raise invalid({"subject_kind": "Choose who this is about."})
    return vals


def _draft_values(body):
    """Autosave: only the fields sent are changed; nothing is required until submit."""
    form, vals = Form(body), {}
    if "subject_kind" in body:
        vals.update(_subject_values(body))
    for key, maximum in DRAFT_TEXT.items():
        if key in body:
            vals[key] = form.text(key, maximum=maximum) or False
    for key, choices in (("category", CATEGORY), ("onset", ONSET), ("urgency_user", URGENCY)):
        if key in body:
            if body[key] and body[key] not in dict(choices):
                form.errors[key] = "Choose one of the options."
            else:
                vals[key] = body[key] or False
    if vals.get("urgency_user"):
        vals["urgency"] = vals["urgency_user"]
    for key in ("affected_count", "dead_count"):
        if key in body:
            number = body[key] or 0
            if not isinstance(number, int) or not 0 <= number <= 10 ** 7:
                form.errors[key] = "Enter a whole number."
            else:
                vals[key] = number
    if "symptom_ids" in body:
        ids = [i for i in body["symptom_ids"] or [] if isinstance(i, int)]
        vals["symptom_ids"] = [(6, 0, request.env["kach_vet.symptom"].sudo().search([("id", "in", ids)]).ids)]
    if form.errors:
        raise invalid(form.errors)
    return vals


class KachVetConsultationsApi(http.Controller):

    @api_route("/consultations/options")
    def options(self, body, **params):
        Case = request.env["kach_vet.consultation"].sudo()
        subjects = _subjects()
        open_now = Case._kach_vet_open_now()
        return {
            "subjects": [{"kind": kind, "id": r.id, "name": r.name, "species_id": r.species_id.id or None,
                          "species": r.species_id.name or None} for kind, records in subjects.items() for r in records],
            "categories": [{"id": k, "label": v} for k, v in CATEGORY], "onsets": [{"id": k, "label": v} for k, v in ONSET],
            "urgencies": [{"id": k, "label": v} for k, v in URGENCY],
            "open_now": open_now, "opens_at": None if open_now else Case._kach_vet_next_open(),
            "routine_due": Case._kach_vet_due("routine", fields.Datetime.now()),
            "reply_hours": Case._kach_vet_param("sla_soon_hours", 4.0), "suspended": _partner().kach_vet_vet_suspended,
        }

    @api_route("/consultations", methods=("GET", "POST"), idempotent=True)
    def cases(self, body, **params):
        Case = request.env["kach_vet.consultation"].sudo()
        if request.httprequest.method == "GET":
            limit, offset = paging(params)
            states = ("resolved", "closed", "cancelled") if params.get("tab") == "closed" else ("draft",) + OPEN
            found = Case.search([("partner_id", "=", _partner().id), ("state", "in", states)],
                                order="write_date desc", limit=limit + 1, offset=offset)
            return page(found, limit, offset, ser_card)
        _allowed()
        vals = _draft_values(body)
        product_id, article_id = body.get("product_id"), body.get("article_id")
        if isinstance(product_id, int):
            Product = request.env["product.template"].sudo()
            product = Product.search(Product._kach_vet_published_domain() + [("id", "=", product_id)])
            if product:
                vals.update(product_id=product.id, category="product")
        if isinstance(article_id, int):
            Article = request.env["kach_vet.article"].sudo()
            article = Article.search(Article._kach_vet_published_domain() + [("id", "=", article_id)])
            vals["article_id"] = article.id
        case = Case.create(dict(vals, partner_id=_partner().id, state="draft", source="app"))
        return ser_case(case), 201

    @api_route("/consultations/<int:case_id>", methods=("GET", "PATCH", "DELETE"), rate=(240, 60))
    def case(self, body, case_id, **params):
        method = request.httprequest.method
        if method == "GET":
            case = _case(case_id)
            if case.state != "draft":
                case.customer_seen_on = fields.Datetime.now()
            return ser_case(case)
        case = _case(case_id, ("draft",))
        if method == "DELETE":
            request.env["ir.attachment"].sudo().search(
                [("res_model", "=", case._name), ("res_id", "=", case.id)]).unlink()
            case.unlink()
            return {"ok": True}
        case.write(_draft_values(body))
        return ser_case(case)

    @api_route("/consultations/<int:case_id>/files", methods=("POST",), rate=(60, 60))
    def files(self, body, case_id, **params):
        _allowed()
        case = _case(case_id, ("draft",) + OPEN)
        name, raw, mimetype = read_upload()
        kind = mimetype.split("/")[0]
        same = case.attachment_ids.filtered(lambda a: a.mimetype.startswith(kind + "/"))
        if case.state == "draft" and (len(case.attachment_ids) >= MAX_FILES
                                      or (kind == "image" and len(same) >= MAX_PHOTOS) or (kind == "video" and len(same) >= MAX_VIDEOS)):
            raise ApiError(422, "business_rule", "Up to %s photos and %s videos." % (MAX_PHOTOS, MAX_VIDEOS))
        attachment = request.env["ir.attachment"].sudo().create(
            {"name": name, "raw": raw, "mimetype": mimetype, "res_model": case._name, "res_id": case.id})
        case.attachment_ids = [(4, attachment.id)]
        return ser_file(attachment), 201

    @api_route("/consultations/<int:case_id>/files/<int:attachment_id>", methods=("DELETE",))
    def file(self, body, case_id, attachment_id, **params):
        case = _case(case_id, ("draft",))
        case.attachment_ids.filtered(lambda a: a.id == attachment_id).unlink()
        return {"ok": True}

    @api_route("/consultations/<int:case_id>/submit", methods=("POST",), rate=(10, 3600), idempotent=True)
    def submit(self, body, case_id, **params):
        _allowed()
        case = _case(case_id, ("draft",))
        errors = {}
        if not case.category:
            errors["category"] = "Choose what this is about."
        if len(case.subject or "") < 3:
            errors["subject"] = "Give it a short title."
        if len(case.description or "") < 10:
            errors["description"] = "Describe what is happening."
        if errors:
            raise invalid(errors)
        share = body.get("consent_history") is True and bool(case.animal_id or case.unit_id or case.farm_id)
        if share:
            request.env["kach_vet.consent"].sudo().create({
                "partner_id": _partner().id, "consent_type": "vet_sharing", "granted": True, "channel": "app",
                "ip": request.httprequest.remote_addr})
        case.write({"state": "submitted", "consent_history": share})
        case._kach_vet_on_submit()
        if _partner().sudo()._kach_vet_consented("analytics"):  # sudo: the caller's own consent
            request.env["kach_vet.event"].sudo().create({
                "event_type": "consultation", "partner_id": _partner().id, "species_id": case.species_id.id,
                "state_id": _partner().state_id.id, "platform": "web"})
        return ser_case(case)

    @api_route("/consultations/<int:case_id>/messages", methods=("POST",))
    def messages(self, body, case_id, **params):
        _allowed()
        case = _case(case_id, OPEN)
        check_rate("case-message:%s" % case.id, 30, 60)
        client_uuid = str(body.get("client_uuid") or "")[:64] or False
        sent = client_uuid and case.message_ids.filtered(lambda m: m.client_uuid == client_uuid)
        if sent:  # a retry of a message that did arrive
            return _message(sent)
        ids = [i for i in body.get("attachment_ids") or [] if isinstance(i, int)]
        files = case.attachment_ids.filtered(lambda a: a.id in ids) - case.message_ids.attachment_ids
        text = str(body.get("body") or "").strip()
        if len(text) > MESSAGE_LENGTH:
            raise invalid({"body": "Use no more than %s characters." % MESSAGE_LENGTH})
        if not text and not files:
            raise invalid({"body": "Write a message."})
        return _message(case._kach_vet_customer_message(text or "Sent a file", files, client_uuid)), 201

    @api_route("/consultations/<int:case_id>/<string:action>", methods=("POST",))
    def act(self, body, case_id, action, **params):
        case = _case(case_id)
        if action == "cancel":
            if case.state not in OPEN:
                raise ApiError(409, "conflict", "This request can no longer be cancelled.")
            case.action_cancel()
        elif action == "reopen":
            if not case._kach_vet_can_reopen():
                raise ApiError(409, "conflict", "The time to reopen has passed. Start a new request.")
            case.action_reopen()
            case._post("system", "Reopened by the customer.")
        elif action == "rating":
            stars = body.get("rating")
            if not isinstance(stars, int) or not 1 <= stars <= 5:
                raise invalid({"rating": "Choose 1 to 5 stars."})
            if case.state not in ("resolved", "closed") or case.rating:
                raise ApiError(409, "conflict", "This request cannot be rated.")
            case.write({"rating": stars, "rating_comment": str(body.get("comment") or "").strip()[:500] or False})
            if case.state == "resolved":
                case.action_close()
        else:
            raise not_found()
        return ser_case(case)


class KachVetCaseFiles(http.Controller):

    def _stream(self, record, field, **kwargs):
        return request.env["ir.binary"].sudo()._get_stream_from(record, field, **kwargs).get_response()

    @http.route("/app/case-file/<int:attachment_id>", type="http", auth="public", methods=["GET"])
    @signed_in_file
    def file(self, attachment_id):
        attachment = request.env["ir.attachment"].sudo().search(
            [("id", "=", attachment_id), ("res_model", "=", "kach_vet.consultation")])
        case = request.env["kach_vet.consultation"].sudo().search(
            [("id", "=", attachment.res_id), ("partner_id", "=", _partner().id)]) if attachment else None
        if not case or attachment in case.message_ids.filtered(lambda m: m.is_internal or m.hidden).attachment_ids:
            raise request.not_found()
        return self._stream(attachment, "raw", filename=attachment.name)

    @http.route("/app/vet-photo/<int:case_id>", type="http", auth="public", methods=["GET"])
    @signed_in_file
    def photo(self, case_id):
        case = request.env["kach_vet.consultation"].sudo().search([("id", "=", case_id), ("partner_id", "=", _partner().id)])
        if not case.vet_id:
            raise request.not_found()
        return self._stream(case.vet_id, "image_128")
