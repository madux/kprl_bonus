"""The professional dashboard (plan "Professional dashboard (/app/pro)").

A case is always looked up as the signed-in professional first, so the record rules decide which cases they
reach (their own and unassigned ones; managers reach all). Only then does sudo() do the work, because the
case touches the customer, reminders and history, and because a vet who hands a case on can no longer see it.
"""
import functools
from datetime import timedelta

import psycopg2

from odoo import fields, http
from odoo.http import request

from ..models.kach_vet_consultation import (CATEGORY, MESSAGE_LENGTH, ONSET, OPEN, OUTCOME_LENGTH, OUTCOMES, STATES,
                                            URGENCY)
from ..models.kach_vet_pro import MAX_REMIND_DAYS
from .animals import _files, ser_event
from .appointments import ser_appointment
from .base import ApiError, api_route, check_rate, invalid, not_found, signed_in_file
from .consultations import _about, _message, read_upload
from .farms import _mask, _today, ser_day

ROWS = 100
RESOLVED_DAYS = 7  # the plan's "Resolved (7 days)" queue
RATING_DAYS = 30  # the plan's "My rating (30 days)"
DAILY_ROWS = 14
ORDER = "urgency desc, sla_due_at, id"  # urgent, soon, routine happen to sort alphabetically
PENDING_FILE = "kach_vet.consultation.message"  # an uploaded file belongs to nothing until its message is sent
REASON_LENGTH = 500


def pro_route(path, **options):
    """api_route for professionals only. Anyone else is told nothing is here."""
    def decorate(func):
        @functools.wraps(func)
        def guarded(self, body, **params):
            if not request.env.user.has_group("kach_vet.group_kach_vet_vet"):
                raise not_found()
            return func(self, body, **params)
        return api_route("/pro" + path, **options)(guarded)
    return decorate


def _is_manager():
    return request.env.user.has_group("kach_vet.group_kach_vet_manager")


def _me():
    return request.env.user.employee_id.sudo()  # sudo: the caller's own employee record


def _case(case_id):
    """A case the record rules let the caller see, ready to be worked on."""
    case = request.env["kach_vet.consultation"].search([("id", "=", case_id), ("state", "!=", "draft")])
    if not case:
        raise not_found()
    return case.sudo()


def _working(case_id, states=OPEN):
    """A case the caller may act on: their own, or any case that somebody has for a manager."""
    case = _case(case_id)
    if not case.vet_id:
        raise ApiError(409, "conflict", "Claim the case first.")
    if case.state not in states:
        raise ApiError(409, "conflict", "This case is no longer open. Reload to see the latest.")
    return case


def _reason(body, required=True):
    reason = str(body.get("reason") or "").strip()
    if required and not reason:
        raise invalid({"reason": "Give a reason."})
    if len(reason) > REASON_LENGTH:
        raise invalid({"reason": "Use no more than %s characters." % REASON_LENGTH})
    return reason


# ---------------------------------------------------------------------- queues and figures
def _queues():
    me = _me()
    species = me.kach_vet_species_ids.ids
    new = [("vet_id", "=", False), ("state", "in", OPEN)]
    if species:  # a professional with no species set covers all of them
        new += ["|", ("species_id", "=", False), ("species_id", "in", species)]
    mine = [("vet_id", "=", me.id or 0)]
    since = fields.Datetime.now() - timedelta(days=RESOLVED_DAYS)
    queues = {
        "new": new,
        "mine": mine + [("state", "in", ("assigned", "in_progress"))],
        "awaiting": mine + [("state", "=", "awaiting")],
        "resolved": mine + [("state", "in", ("resolved", "closed")), ("resolved_on", ">=", since)],
    }
    if _is_manager():
        queues["all"] = [("state", "in", OPEN)]
    return queues


def _appointments():
    return request.env["kach_vet.appointment"].search(
        [("vet_id", "=", _me().id or 0), ("state", "=", "booked")], order="start", limit=ROWS)


def _kpis():
    # sudo: only totals for the whole service leave here, as the plan's KPI strip asks
    Case = request.env["kach_vet.consultation"].sudo()
    now = fields.Datetime.now()
    midnight = fields.Datetime.to_datetime(_today()) - timedelta(hours=1)  # 00:00 in Nigeria, UTC+1 all year
    open_cases = [("state", "in", OPEN)]
    answered = Case.search([("first_reply_on", ">=", midnight)])
    mine = [("vet_id", "=", _me().id or 0)]
    rated = Case.search(mine + [("rating", ">", 0), ("closed_on", ">=", now - timedelta(days=RATING_DAYS))]) if _me() else Case
    hours = answered.mapped("response_hours")
    stars = rated.mapped("rating")
    return {
        "open": Case.search_count(open_cases),
        "unassigned": Case.search_count(open_cases + [("vet_id", "=", False)]),
        "breaching": Case.search_count(open_cases + [("first_reply_on", "=", False), ("sla_due_at", "<", now)]),
        "mine": Case.search_count(mine + [("state", "in", ("assigned", "in_progress"))]) if _me() else 0,
        "first_reply_minutes": round(sum(hours) * 60 / len(hours)) if hours else None,
        "rating": round(sum(stars) / len(stars), 1) if stars else None,
        "rated": len(stars),
    }


def _subject_line(case):
    """"Pen B · 2,000 broilers", "Bingo · Dog"."""
    unit = case.unit_id
    if unit:
        kind = dict(unit._fields["purpose"].selection).get(unit.purpose) if unit.purpose not in (False, "other") else None
        return "%s · %s %s" % (unit.name, format(unit.headcount_current, ","), (kind or unit.species_id.name or "").lower())
    record = case.animal_id or case.farm_id
    return " · ".join(filter(None, [record.name, case.species_id.name])) or None


def ser_row(case):
    return {
        "id": case.id, "reference": case.name, "customer": case.partner_id.name, "subject": case.subject or None,
        "about": _subject_line(case), "species": case.species_id.name or None,
        "category": dict(CATEGORY).get(case.category), "state": case.state, "state_label": dict(STATES)[case.state],
        "urgency": case.urgency, "urgency_label": dict(URGENCY)[case.urgency],
        "submitted_on": case.submitted_on or None, "sla": case.sla_state or None, "due": case.sla_due_at or None,
        "assignee": case.vet_id.name or None, "mine": bool(case.vet_id) and case.vet_id == _me(),
        "flagged": bool(case.flagged_on),
        "unread": bool(case.message_ids.filtered(lambda m: m.author_kind == "customer" and not m.read_at)),
    }


# ---------------------------------------------------------------------- one case
def _subject(case):
    return case.animal_id or case.unit_id or case.farm_id


def _records(case):
    """The health records the customer agreed to share with this case."""
    subject = _subject(case)
    if not subject or not case.consent_history:
        return request.env["kach_vet.health.record"].sudo()
    return subject.record_ids.sorted(lambda r: (r.date, r.id), reverse=True)


def _file(case, attachment):
    return {"id": attachment.id, "name": attachment.name, "mimetype": attachment.mimetype,
            "size": attachment.file_size, "url": "/app/pro-file/%s/%s" % (case.id, attachment.id)}


def _ser_message(case, message):
    data = _message(message)
    data.update(files=[_file(case, a) for a in message.attachment_ids], internal=message.is_internal, hidden=message.hidden)
    for row, line in zip(data["recommendation"], message.prescription_ids):
        row["remind_days"] = line.remind_days or None
    return data


def _history(case):
    """What the customer shared. Without consent only the subject's name, species and number are shown."""
    subject = _subject(case)
    if not subject:
        return None
    about = dict(_about(case), line=_subject_line(case))
    if not case.consent_history:
        return {"shared": False, "about": about}
    facts = []
    data = {"shared": True, "about": about, "facts": facts, "allergies": None, "days": []}
    if case.animal_id:
        animal = case.animal_id
        facts += [("Breed", animal.breed_id.name), ("Age", animal.age_label),
                  ("Sex", dict(animal._fields["sex"].selection).get(animal.sex)),
                  ("Weight", "%g kg" % animal.weight if animal.weight else None)]
        data["allergies"] = animal.allergies or None
    elif case.unit_id:
        unit = case.unit_id
        age = unit._kach_vet_age_days()
        stages = dict(unit._fields["production_stage"]._description_selection(request.env))
        programmes = request.env["kach_vet.reminder"].sudo().search(
            [("unit_id", "=", unit.id), ("programme_id", "!=", False)]).programme_id
        facts += [("Age", "%s days" % age if age is not None else None),
                  ("Alive", "%s of %s" % (format(unit.headcount_current, ","), format(unit.initial_count, ","))),
                  ("Stage", stages.get(unit.production_stage)), ("Breed", unit.breed_id.name),
                  ("Programme", ", ".join(programmes.mapped("name"))), ("Feed", unit.feed_brand)]
        data["days"] = [ser_day(d) for d in unit.daily_ids.sorted("date", reverse=True)[:DAILY_ROWS]]
    else:
        farm = case.farm_id
        facts += [("Farm type", dict(farm._fields["farm_type"]._description_selection(request.env)).get(farm.farm_type)),
                  ("Flocks and herds", str(len(farm.unit_ids.filtered(lambda u: u.status == "active"))))]
    data["facts"] = [{"label": label, "value": value} for label, value in facts if value]
    events = []
    for record in _records(case):
        events.append(dict(ser_event(record), files=[_file(case, a) for a in _files(record)]))
    data["events"] = events
    link = "animal_id" if case.animal_id else "unit_id" if case.unit_id else "farm_id"
    previous = request.env["kach_vet.consultation"].sudo().search(
        [("id", "!=", case.id), ("partner_id", "=", case.partner_id.id), (link, "=", subject.id), ("state", "!=", "draft")],
        order="create_date desc", limit=20)
    data["previous"] = [{"id": c.id, "reference": c.name, "subject": c.subject or None, "date": c.submitted_on or c.create_date,
                         "state_label": dict(STATES)[c.state], "outcome": c.outcome_summary or None,
                         "outcome_category": dict(OUTCOMES).get(c.outcome_category)} for c in previous]
    return data


def ser_case(case):
    partner = case.partner_id
    diseases = request.env["kach_vet.disease"].sudo().search([]).filtered(
        lambda d: not d.species_ids or not case.species_id or case.species_id in d.species_ids)
    data = dict(
        ser_row(case), description=case.description or None, symptoms=case.symptom_ids.mapped("name"),
        onset=dict(ONSET).get(case.onset), affected_count=case.affected_count or None, dead_count=case.dead_count or None,
        assistant_chat=[{"id": m.id, "from": m.author, "text": m.body} for m in case.sudo().ai_chat_id.message_ids],
        product=case.product_id.name or None, first_reply_on=case.first_reply_on or None,
        customer_card={
            "name": partner.name, "location": ", ".join(filter(None, [partner.city, partner.state_id.name])) or None,
            "account_type": dict(partner._fields["kach_vet_type"].selection).get(partner.kach_vet_type),
            "phone": _mask((partner.kach_vet_phone or partner.phone or partner.mobile or "").replace(" ", "")),
        },
        history=_history(case), messages=[_ser_message(case, m) for m in case.message_ids],
        files=[_file(case, a) for a in case.attachment_ids - case.message_ids.attachment_ids],
        outcome={"summary": case.outcome_summary, "category": dict(OUTCOMES).get(case.outcome_category),
                 "date": case.resolved_on} if case.outcome_summary and case.state not in OPEN else None,
        rating=case.rating or None, rating_comment=case.rating_comment or None,
        open=case.state in OPEN, can_claim=case.state in OPEN and not case.vet_id,
        can_work=case.state in OPEN and bool(case.vet_id),
        # only the case's own professional turns calls on and makes them
        own=bool(case.vet_id) and case.vet_id == _me(), calls_enabled=case.calls_enabled,
        can_call=case.vet_id == _me() and case._kach_vet_can_call(),
        diseases=[{"id": d.id, "name": d.name, "checks": d._kach_vet_checks()} for d in diseases],
        flag={"disease": case.disease_id.name, "on": case.flagged_on, "by": case.flagged_by_id.name} if case.flagged_on else None,
    )
    return data


class KachVetProApi(http.Controller):

    @pro_route("/summary")
    def summary(self, body, **params):
        """The KPI strip and the number waiting in each queue. Polled."""
        Case = request.env["kach_vet.consultation"]
        counts = {key: Case.search_count(domain) for key, domain in _queues().items()}
        counts["appointments"] = len(_appointments())
        return {"kpis": _kpis(), "counts": counts, "is_manager": _is_manager(), "can_claim": bool(_me().kach_vet_is_vet)}

    @pro_route("/queue")
    def queue(self, body, **params):
        name = params.get("queue") or "new"
        if name == "appointments":
            return {"items": [dict(ser_appointment(a.sudo()), customer=a.sudo().partner_id.name, phone=None)
                              for a in _appointments()]}
        domain = _queues().get(name)
        if domain is None:
            raise not_found()
        order = "resolved_on desc" if name == "resolved" else ORDER
        return {"items": [ser_row(c) for c in request.env["kach_vet.consultation"].search(domain, order=order, limit=ROWS).sudo()]}

    @pro_route("/options")
    def options(self, body, **params):
        """What the workspace's menus offer."""
        vets = request.env["hr.employee"].sudo().search([("kach_vet_is_vet", "=", True), ("user_id", "!=", False)], order="name")
        return {
            "professionals": [{"id": v.id, "name": v.name, "role": v.job_title or dict(v._fields["kach_vet_role"].selection).get(v.kach_vet_role),
                               "species": v.kach_vet_species_ids.mapped("name"), "me": v == _me()} for v in vets],
            "canned": [{"id": c.id, "shortcut": c.shortcut, "body": c.body} for c in request.env["kach_vet.canned.reply"].search([])],
            "outcomes": [{"id": k, "label": v} for k, v in OUTCOMES], "urgencies": [{"id": k, "label": v} for k, v in URGENCY],
            "outcome_length": OUTCOME_LENGTH, "max_remind_days": MAX_REMIND_DAYS,
        }

    @pro_route("/cases/<int:case_id>", rate=(240, 60))
    def case(self, body, case_id, **params):
        case = _case(case_id)
        Audit = request.env["kach_vet.audit"]
        # every opening is logged; an open screen asking for news is logged once an hour
        recent = params.get("poll") and Audit.sudo().search_count([
            ("user_id", "=", request.env.uid), ("action", "=", "case_view"), ("res_model", "=", case._name),
            ("res_id", "=", case.id), ("create_date", ">=", fields.Datetime.now() - timedelta(hours=1))], limit=1)
        if not recent:
            Audit._kach_vet_log("case_view", case)
        if case.vet_id == _me() or not case.vet_id:  # a manager looking on is not the reader the customer waits for
            case.message_ids.filtered(lambda m: m.author_kind == "customer" and not m.read_at).write(
                {"read_at": fields.Datetime.now()})
        return ser_case(case)

    @pro_route("/cases/<int:case_id>/claim", methods=("POST",))
    def claim(self, body, case_id, **params):
        me = _me()
        if not me.kach_vet_is_vet:
            raise ApiError(422, "business_rule", "Your employee record is not marked as a KachCare professional.")
        taken = ApiError(409, "conflict", "Someone else has just taken this case.")
        try:
            with request.env.cr.savepoint():  # two people pressing Claim together: the first one gets it
                request.env.cr.execute("SELECT vet_id, state FROM kach_vet_consultation WHERE id = %s AND state != 'draft' "
                                       "FOR UPDATE NOWAIT", [case_id])
                row = request.env.cr.fetchone()
        except (psycopg2.errors.LockNotAvailable, psycopg2.errors.SerializationFailure):
            raise taken
        if not row:
            raise not_found()
        if row[0] and row[0] != me.id:
            raise taken
        case = _case(case_id)
        if case.state not in OPEN:
            raise ApiError(409, "conflict", "This case is no longer open. Reload to see the latest.")
        if not case.vet_id:
            case._kach_vet_assign(me)
        return ser_case(case)

    @pro_route("/cases/<int:case_id>/assign", methods=("POST",))
    def assign(self, body, case_id, **params):
        case = _case(case_id)
        if case.state not in OPEN:
            raise ApiError(409, "conflict", "This case is no longer open. Reload to see the latest.")
        employee_id = body.get("employee_id")
        employee = request.env["hr.employee"].sudo().search(
            [("id", "=", employee_id if isinstance(employee_id, int) else 0), ("kach_vet_is_vet", "=", True), ("user_id", "!=", False)])
        if not employee:
            raise invalid({"employee_id": "Choose a professional."})
        case._kach_vet_assign(employee, _reason(body, required=bool(case.vet_id)))
        # a vet who hands a case on can no longer open it
        return {"ok": True, "visible": _is_manager() or employee == _me()}

    @pro_route("/cases/<int:case_id>/urgency", methods=("POST",))
    def urgency(self, body, case_id, **params):
        case = _case(case_id)
        if case.state not in OPEN:
            raise ApiError(409, "conflict", "This case is no longer open. Reload to see the latest.")
        if body.get("urgency") not in dict(URGENCY):
            raise invalid({"urgency": "Choose how urgent it is."})
        case._kach_vet_set_urgency(body["urgency"])
        return ser_case(case)

    @pro_route("/cases/<int:case_id>/files", methods=("POST",), rate=(60, 60))
    def files(self, body, case_id, **params):
        case = _working(case_id)
        name, raw, mimetype = read_upload()
        attachment = request.env["ir.attachment"].sudo().create(
            {"name": name, "raw": raw, "mimetype": mimetype, "res_model": PENDING_FILE, "res_id": 0})
        return _file(case, attachment), 201

    @pro_route("/cases/<int:case_id>/messages", methods=("POST",))
    def messages(self, body, case_id, **params):
        """A reply, a product card, a request for information (`wait`) or an internal note (`internal`)."""
        case = _working(case_id)
        check_rate("pro-message:%s" % request.env.uid, 60, 60)
        client_uuid = str(body.get("client_uuid") or "")[:64] or False
        sent = client_uuid and case.message_ids.filtered(lambda m: m.client_uuid == client_uuid)
        if sent:  # a retry of a message that did arrive
            return ser_case(case)
        text = str(body.get("body") or "").strip()
        if len(text) > MESSAGE_LENGTH:
            raise invalid({"body": "Use no more than %s characters." % MESSAGE_LENGTH})
        ids = [i for i in body.get("attachment_ids") or [] if isinstance(i, int)]
        # sudo: limited to files this person uploaded here and has not sent yet
        files = request.env["ir.attachment"].sudo().search(
            [("id", "in", ids), ("res_model", "=", PENDING_FILE), ("res_id", "=", 0), ("create_uid", "=", request.env.uid)])
        product = self._product(body)
        internal, wait = body.get("internal") is True, body.get("wait") is True
        if not text and (wait or not (files or product)):
            raise invalid({"body": "Write a message."})
        case._post("professional", text or (product.kach_vet_version_id.name if product else "Sent a file"), files,
                   notify=not internal, client_uuid=client_uuid, is_internal=internal, product_id=product.id)
        files.write({"res_model": case._name, "res_id": case.id})
        if not internal:
            draft = case.reply_text  # what is typed in the back office stays there
            case._kach_vet_replied()
            case.reply_text = draft
            if wait:
                case.action_wait()
        return ser_case(case), 201

    def _product(self, body):
        Product = request.env["product.template"].sudo()  # sudo: published product information is public
        product_id = body.get("product_id")
        if not product_id:
            return Product
        product = Product.search(Product._kach_vet_published_domain() + [("id", "=", product_id if isinstance(product_id, int) else 0)])
        if not product:
            raise invalid({"product_id": "This product is no longer available."})
        return product

    @pro_route("/cases/<int:case_id>/recommendation", methods=("POST",), idempotent=True)
    def recommendation(self, body, case_id, **params):
        case = _working(case_id)
        product = self._product(body)
        errors, vals = {}, {"consultation_id": case.id, "product_id": product.id}
        for key, field, size in (("dose", "dose", 200), ("duration", "duration", 120), ("instructions", "description", 500)):
            vals[field] = str(body.get(key) or "").strip()
            if len(vals[field]) > size:
                errors[key] = "Use no more than %s characters." % size
        if not product and not vals["description"]:
            errors["instructions"] = "Choose a product or write the instructions."
        vals["description"] = vals["description"] or product.name
        days = body.get("remind_days") or 0
        if not isinstance(days, int) or not 0 <= days <= MAX_REMIND_DAYS:
            errors["remind_days"] = "Enter 1 to %s days." % MAX_REMIND_DAYS
        if errors:
            raise invalid(errors)
        line = request.env["kach_vet.prescription"].sudo().create(dict(vals, remind_days=days))
        case._kach_vet_recommend(line)
        return ser_case(case), 201

    @pro_route("/cases/<int:case_id>/call", methods=("POST",), rate=(60, 3600))
    def call(self, body, case_id, **params):
        """The full number, for the call button. Asking for it is logged on the case."""
        case = _case(case_id)
        number = case.partner_id.kach_vet_phone or case.partner_id.phone or case.partner_id.mobile
        if not number:
            raise ApiError(422, "business_rule", "This customer has no phone number.")
        case._kach_vet_note("Call to the customer.")
        request.env["kach_vet.audit"]._kach_vet_log("case_call", case)
        return {"phone": number}

    @pro_route("/cases/<int:case_id>/calls", methods=("POST",))
    def calls(self, body, case_id, **params):
        """Turn voice and video calls inside KachCare on or off for this case."""
        case = _working(case_id)
        if case.vet_id != _me():
            raise ApiError(409, "conflict", "Only the professional who has the case can change this.")
        case._kach_vet_allow_calls(body.get("enabled") is True)
        return ser_case(case)

    @pro_route("/cases/<int:case_id>/escalate", methods=("POST",), rate=(20, 3600))
    def escalate(self, body, case_id, **params):
        case = _working(case_id)
        case._kach_vet_escalate(_reason(body))
        return ser_case(case)

    @pro_route("/cases/<int:case_id>/flag", methods=("POST",), rate=(20, 3600))
    def flag(self, body, case_id, **params):
        case = _working(case_id)
        disease_id = body.get("disease_id")
        disease = request.env["kach_vet.disease"].sudo().search([("id", "=", disease_id if isinstance(disease_id, int) else 0)])
        if not disease:
            raise invalid({"disease_id": "Choose the disease."})
        if case.disease_id == disease:
            raise ApiError(409, "conflict", "This is already flagged.")
        ticked = body.get("checks") if isinstance(body.get("checks"), list) else []
        case._kach_vet_flag(disease, [c for c in disease._kach_vet_checks() if c in ticked])
        return ser_case(case)

    @pro_route("/cases/<int:case_id>/resolve", methods=("POST",))
    def resolve(self, body, case_id, **params):
        case = _working(case_id)
        summary, category = str(body.get("summary") or "").strip()[:MESSAGE_LENGTH], body.get("category")
        errors = {}
        if len(summary) < OUTCOME_LENGTH:
            errors["summary"] = "Write at least %s characters." % OUTCOME_LENGTH
        if category not in dict(OUTCOMES):
            errors["category"] = "Choose the kind of outcome."
        if errors:
            raise invalid(errors)
        case.write({"outcome_summary": summary, "outcome_category": category})
        case.action_resolve()
        return ser_case(case)

    @pro_route("/appointments/<int:appointment_id>/<string:action>", methods=("POST",))
    def appointment(self, body, appointment_id, action, **params):
        found = request.env["kach_vet.appointment"].search([("id", "=", appointment_id)])
        if not found or action not in ("done", "cancel"):
            raise not_found()
        if action == "done":
            found.action_done()
        else:
            found.action_cancel()
        return {"ok": True}

    @http.route("/app/pro-file/<int:case_id>/<int:attachment_id>", type="http", auth="public", methods=["GET"])
    @signed_in_file
    def file(self, case_id, attachment_id):
        """A file of a case the caller can see: on the case, or in the history shared with it."""
        if not request.env.user.has_group("kach_vet.group_kach_vet_vet"):
            raise request.not_found()
        case = request.env["kach_vet.consultation"].search([("id", "=", case_id), ("state", "!=", "draft")]).sudo()
        attachment = request.env["ir.attachment"].sudo().browse(attachment_id).exists()
        if not case or not attachment or attachment.res_field:
            raise request.not_found()
        allowed = (attachment.res_model == case._name and attachment.res_id == case.id) \
            or (attachment.res_model == PENDING_FILE and not attachment.res_id and attachment.create_uid == request.env.user) \
            or (attachment.res_model == "kach_vet.health.record" and attachment.res_id in _records(case).ids)
        if not allowed:
            raise request.not_found()
        response = request.env["ir.binary"].sudo()._get_stream_from(attachment, "raw", filename=attachment.name).get_response()
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
