"""My Animals and health history (plan S6-S9). Runs as the signed-in user, so record rules apply."""
import base64
from datetime import timedelta

from odoo import fields, http
from odoo.http import request

from .base import ApiError, api_route, invalid, not_found, page, paging, signed_in_file
from .validators import Form

SEXES = ("male", "female", "unknown")
LEFT = ("sold", "deceased", "lost", "transferred")
# types an owner can record (plan S9); "death" goes through the status endpoint
EVENT_TYPES = ("vaccination", "deworming", "medication", "disease", "checkup", "weight", "note")
ROUTE_KEYS = ("oral", "im", "sc", "iv", "water", "feed", "topical", "spray", "eye")
RESTORE_DAYS = 30
MAX_PHOTO = 700 * 1024  # decoded bytes; the app shrinks photos before sending
# plan error table: images 10 MB, PDF 15 MB. Type is read from the file's first bytes, not its name.
FILE_TYPES = ((b"\xff\xd8\xff", "image/jpeg", 10), (b"\x89PNG\r\n", "image/png", 10), (b"%PDF-", "application/pdf", 15))
FREQUENCIES = ("once", "daily", "twice", "hours", "days")
DUE_SOON_DAYS = 7
MAX_DOSE_REMINDERS = 60
# the owner's words where the staff labels differ (plan S9)
OWNER_LABELS = {"weight": "Weight", "disease": "Illness or injury", "mortality": "Death", "medication": "Medication / treatment"}


def _partner():
    return request.env.user.partner_id


def _animal(animal_id, deleted=False):
    domain = [("id", "=", animal_id), ("partner_id", "=", _partner().id)]
    if deleted:
        domain += [("active", "=", False), ("deleted_on", ">=", fields.Datetime.now() - timedelta(days=RESTORE_DAYS))]
    animal = request.env["kach_vet.animal"].search(domain, limit=1)
    if not animal:
        raise not_found()
    return animal


def _number(form, key, low, high, message):
    value = form.body.get(key)
    if value in (None, ""):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        value = None
    if value is None or not low <= value <= high:
        form.errors[key] = message
        return None
    return value


def _date(form, key, default=None, past=True):
    raw = form.body.get(key)
    if not raw:
        return default
    try:
        value = fields.Date.to_date(str(raw))
    except ValueError:
        form.errors[key] = "Enter a valid date."
        return default
    if past and value > fields.Date.context_today(request.env.user):
        form.errors[key] = "This date cannot be in the future."
    return value


def _confirm(body, message):
    if not body.get("confirm"):
        raise ApiError(409, "confirm_required", message)


def ser_event(record):
    product = record.sudo().product_id  # sudo: the name of a product on the owner's own record
    staff = record.sudo().done_by_id
    return {
        "id": record.id, "type": record.record_type,
        "type_label": OWNER_LABELS.get(record.record_type) or dict(record._fields["record_type"].selection)[record.record_type],
        "date": record.date, "summary": record.summary, "product_name": product.name or record.product_free_text or None,
        "dose": record.dose or None, "route": record.route or None, "batch_number": record.batch_number or None,
        "given_by": record.given_by or None, "vet_name": record.vet_name or None, "weight": record.weight or None,
        "condition": record.condition or None, "notes": record.notes or None, "next_due_date": record.next_due_date or None,
        "editable": record.source == "user", "recorded_by": staff.name if record.source != "user" and staff else None,
        "product_id": product.id or None, "frequency": record.frequency or None,
        "frequency_interval": record.frequency_interval or None, "duration_days": record.duration_days or None,
        "end_date": record.end_date or None, "withdrawal_end_date": record.withdrawal_end_date or None,
        "symptoms": [{"id": x.id, "name": x.name} for x in record.symptom_ids],
        "files": [ser_file(a) for a in _files(record)],
    }


def ser_file(attachment):
    return {"id": attachment.id, "name": attachment.name, "mimetype": attachment.mimetype, "size": attachment.file_size,
            "date": attachment.create_date, "url": "/app/document/%s" % attachment.id}


def _files(record):
    # sudo: the record was already found under the owner's record rule; only its own files are read
    return request.env["ir.attachment"].sudo().search(
        [("res_model", "=", record._name), ("res_id", "=", record.id), ("res_field", "=", False)], order="id desc")


def _upload(record):
    upload = request.httprequest.files.get("file")
    if not upload:
        raise invalid({"file": "Choose a file."})
    raw = upload.read(16 * 1024 * 1024)
    for magic, mimetype, megabytes in FILE_TYPES:
        if raw.startswith(magic):
            if len(raw) > megabytes * 1024 * 1024:
                raise ApiError(413, "file_too_large", "The limit is %s MB." % megabytes)
            name = (upload.filename or "file").replace("\\", "/").split("/")[-1][-100:]
            # sudo: portal users cannot create attachments directly; the record is the owner's
            attachment = request.env["ir.attachment"].sudo().create(
                {"name": name, "raw": raw, "res_model": record._name, "res_id": record.id})
            return ser_file(attachment), 201
    raise ApiError(415, "validation_error", "Use a JPEG or PNG photo, or a PDF.")


def _products(species_id):
    # sudo: approved product information is public in the app; only id and name leave
    Product = request.env["product.template"].sudo()
    return Product.search(Product._kach_vet_published_domain() + [("kach_vet_version_id.species_ids", "in", [species_id])],
                          order="name")


def _care(animal):
    today = fields.Date.context_today(request.env.user)
    treatments = request.env["kach_vet.health.record"].search(
        [("animal_id", "=", animal.id), ("record_type", "=", "medication"), ("end_date", ">=", today)])
    withdrawals = request.env["kach_vet.health.record"].search(
        [("animal_id", "=", animal.id), ("withdrawal_end_date", ">=", today)], order="withdrawal_end_date desc", limit=1)
    food = animal.species_id.code not in ("dog", "cat")
    # sudo: only reference, subject, state and the professional's outcome of this animal's own cases
    cases = request.env["kach_vet.consultation"].sudo().search(
        [("animal_id", "=", animal.id), ("partner_id", "=", _partner().id), ("state", "!=", "draft")],
        order="create_date desc", limit=10)
    return {
        "allergy_list": [{"id": a.id, "substance": a.substance, "reaction": a.reaction or None, "severity": a.severity or None}
                         for a in animal.allergy_ids],
        "treatments": [ser_event(t) for t in treatments],
        "withdrawal_end_date": withdrawals.withdrawal_end_date or None,
        "check_label": bool(food and treatments.filtered(lambda t: not t.withdrawal_end_date)),
        "guidelines": [g.name for g in request.env["kach_vet.care.guideline"]._kach_vet_for(
            animal.species_id, animal._kach_vet_age_days())],
        "consultations": [{"id": c.id, "reference": c.name, "subject": c.subject,
                           "state": dict(c._fields["state"].selection)[c.state],
                           "outcome": c.outcome_summary if c.state in ("resolved", "closed") else None} for c in cases],
    }


def ser_animal(animal, full=False):
    data = {
        "id": animal.id, "name": animal.name, "tag_no": animal.tag_no or None,
        "species_id": animal.species_id.id, "species_name": animal.species_id.name, "species_code": animal.species_id.code,
        "breed_id": animal.breed_id.id or None, "breed_name": animal.breed_id.name or None, "sex": animal.sex,
        "age_label": animal.age_label or None, "weight": animal.weight or None, "status": animal.status,
        "photo_url": "/app/animal-photo/%s?v=%s" % (animal.id, int(animal.write_date.timestamp()))
        if animal.with_context(bin_size=True).image_1920 else None,
        "next_due": None,
    }
    today = fields.Date.context_today(request.env.user)
    due = request.env["kach_vet.reminder"].search(
        [("animal_id", "=", animal.id), ("state", "in", ("scheduled", "sent"))], order="due_date", limit=3)
    if due:
        data["next_due"] = {"name": due[0].name, "date": due[0].due_date, "overdue": due[0].due_date < today}
    if full:
        data.update({
            "birth_date": animal.birth_date or None, "age_estimate_months": animal.age_estimate_months or None,
            "neutered": animal.neutered, "colour_markings": animal.colour_markings or None,
            "allergies": animal.allergies or None, "notes": animal.owner_notes or None,
            "care_notes": animal.care_notes or None,
            "status_date": animal.status_date or None,
            "last_vaccination": animal.last_vaccination or None, "last_deworming": animal.last_deworming or None,
            "reminders": [{"id": r.id, "name": r.name, "date": r.due_date, "overdue": r.due_date < today} for r in due],
        })
        data.update(_care(animal))
    return data


def _allergy_lines(body):
    """The form sends the whole list; None means it was not sent."""
    if "allergy_list" not in body:
        return None
    rows = body.get("allergy_list")
    if not isinstance(rows, list) or len(rows) > 20:
        raise invalid({"allergy_list": "Add up to 20 allergies."})
    lines = []
    for row in rows:
        substance = str((row or {}).get("substance") or "").strip()[:80]
        if substance:
            lines.append({"substance": substance, "reaction": str(row.get("reaction") or "").strip()[:200] or False,
                          "severity": row.get("severity") if row.get("severity") in ("mild", "moderate", "severe") else False})
    return lines


def _set_allergies(animal, lines):
    if lines is None:
        return
    # sudo: owners may only read allergy rows directly; the animal was found under their record rule
    animal.sudo().allergy_ids.unlink()
    request.env["kach_vet.allergy"].sudo().create([dict(line, animal_id=animal.id) for line in lines])


def _event_values(body, species, born, subject):
    """Validate a health record for an animal or a flock. `born` may be None."""
    form = Form(body)
    kind = body.get("type")
    if kind not in EVENT_TYPES:
        raise invalid({"type": "Choose what you want to record."})
    date = _date(form, "date", default=fields.Date.context_today(request.env.user))
    next_due = _date(form, "next_due_date", default=False, past=False)
    if next_due and next_due <= date:
        form.errors["next_due_date"] = "The next date must be after %s." % date.strftime("%d %b %Y")
    weight = _number(form, "weight", 0.01, 2000, "Enter a weight between 0.01 and 2,000 kg.")
    if kind == "weight" and not weight and "weight" not in form.errors:
        form.errors["weight"] = "Enter the weight."
    product = request.env["product.template"]
    if body.get("product_id"):
        product = _products(species.id).filtered(lambda p: p.id == body["product_id"])
        if not product:
            form.errors["product"] = "Choose a product from the list."
    other = False if product else form.text("product", maximum=120) or False
    if kind in ("vaccination", "deworming", "medication") and not product and not other and "product" not in form.errors:
        form.errors["product"] = "Enter the product used."
    vals = {
        "record_type": kind, "date": date, "next_due_date": next_due, "weight": weight or 0.0,
        "product_id": product.id or False, "product_free_text": other,
        "dose": form.text("dose", maximum=120) or False, "batch_number": form.text("batch_number", maximum=60) or False,
        "vet_name": form.text("vet_name", maximum=80) or False, "condition": form.text("condition", maximum=120) or False,
        "notes": form.text("notes", maximum=1000) or False,
        "route": body.get("route") if body.get("route") in ROUTE_KEYS else False,
        "given_by": body.get("given_by") if body.get("given_by") in ("self", "vet", "staff") else False,
        "frequency": False, "frequency_interval": 0, "duration_days": 0,
        "symptom_ids": [(6, 0, [])],
    }
    if kind == "medication":
        vals["frequency"] = body.get("frequency") if body.get("frequency") in FREQUENCIES else False
        interval = _number(form, "frequency_interval", 1, 365, "Enter a number from 1 to 365.")
        days = _number(form, "duration_days", 1, 365, "Enter a number of days from 1 to 365.")
        vals["frequency_interval"] = int(interval or 0) if vals["frequency"] in ("hours", "days") else 0
        vals["duration_days"] = int(days or 0)
    if kind == "disease" and isinstance(body.get("symptom_ids"), list):
        found = request.env["kach_vet.symptom"].search([("id", "in", [i for i in body["symptom_ids"] if isinstance(i, int)])])
        vals["symptom_ids"] = [(6, 0, found.ids)]
    if form.errors:
        raise invalid(form.errors)
    if born and date < born:
        raise invalid({"date": "This date is before %s was born (%s)." % (subject, born.strftime("%d %b %Y"))})
    return vals


def _weight_check(body, animal, weight):
    limit_kg = animal.species_id.weight_max
    if weight and limit_kg and weight > limit_kg:
        _confirm(body, "That's heavy for this species (most are under %g kg). Save anyway?" % limit_kg)


def _dose_reminders(record):
    """One reminder a day, at the default time, for the rest of a course."""
    today = fields.Date.context_today(request.env.user)
    day, rows = max(record.date, today), []
    step = record.frequency_interval if record.frequency == "days" and record.frequency_interval else 1
    while record.end_date and day <= record.end_date and len(rows) < MAX_DOSE_REMINDERS:
        if (day - record.date).days % step == 0:
            rows.append({"name": "Dose of %s · %s" % (record.sudo().product_id.name or record.product_free_text,
                                                 record.animal_id.name or record.unit_id.name),
                         "reminder_type": "medication", "due_date": day, "remind_1d": False, "record_id": record.id, "source": "user",
                         "animal_id": record.animal_id.id, "farm_id": record.farm_id.id, "unit_id": record.unit_id.id,
                         "partner_id": record.partner_id.id})
        day += timedelta(days=1)
    request.env["kach_vet.reminder"].sudo().create(rows)  # sudo: values come from the owner's record


def _own_event(event_id):
    record = request.env["kach_vet.health.record"].search(
        [("id", "=", event_id), ("partner_id", "=", _partner().id), ("source", "=", "user")])
    if not record:
        raise not_found()
    return record


def _animal_values(body, current=None):
    """Validate the add/edit form. With `current`, only the keys sent are changed."""
    form = Form(body)
    sent = lambda key: current is None or key in body
    vals = {}
    for key, field, size in (("name", "name", 60), ("tag_no", "tag_no", 40), ("colour_markings", "colour_markings", 120),
                             ("notes", "owner_notes", 1000)):
        if sent(key):
            vals[field] = form.text(key, maximum=size) or False
    if sent("species_id"):
        species = request.env["kach_vet.species"].browse(body.get("species_id") if isinstance(body.get("species_id"), int) else 0).exists()
        if not species:
            form.errors["species_id"] = "Choose a species."
        else:
            vals["species_id"] = species.id
    if sent("breed_id"):
        breed = request.env["kach_vet.breed"].browse(body.get("breed_id") if isinstance(body.get("breed_id"), int) else 0).exists()
        species_id = vals.get("species_id") or (current and current.species_id.id)
        vals["breed_id"] = breed.id if breed and breed.species_id.id == species_id else False
    if sent("sex"):
        vals["sex"] = body.get("sex") if body.get("sex") in SEXES else "unknown"
    if sent("neutered"):
        vals["neutered"] = bool(body.get("neutered"))
    if sent("birth_date"):
        born = _date(form, "birth_date", default=False)
        if born and born.year < 1990:
            form.errors["birth_date"] = "Enter a date from 1990 onwards."
        vals["birth_date"] = born
    if sent("age_estimate_months"):
        months = _number(form, "age_estimate_months", 0, 600, "Enter a realistic age.")
        vals["age_estimate_months"] = int(months or 0)
        vals["age_estimate_date"] = fields.Date.context_today(request.env.user) if months else False
    if vals.get("birth_date"):
        vals.update(age_estimate_months=0, age_estimate_date=False)

    name = vals.get("name", current.name if current else False)
    tag = vals.get("tag_no", current.tag_no if current else False)
    if not name and not tag:
        form.errors["name"] = "Enter a name or a tag number."
    elif "name" in vals and not vals["name"]:
        vals["name"] = tag
    if form.errors:
        raise invalid(form.errors)
    return vals


class AnimalController(http.Controller):

    @api_route("/species/<int:species_id>/breeds", auth="public")
    def breeds(self, body, species_id):
        breeds = request.env["kach_vet.breed"].sudo().search([("species_id", "=", species_id)])  # sudo: public list
        return [{"id": b.id, "name": b.name} for b in breeds]

    @api_route("/animals", methods=("GET", "POST"), idempotent=True)
    def animals(self, body, **params):
        Animal = request.env["kach_vet.animal"]
        if request.httprequest.method == "GET":
            limit, offset = paging(params)
            domain = [("partner_id", "=", _partner().id),
                      ("status", "in" if params.get("status") == "archived" else "=",
                       LEFT if params.get("status") == "archived" else "active")]
            query = (params.get("q") or "").strip()[:60]
            if query:
                domain += ["|", ("name", "ilike", query), ("tag_no", "ilike", query)]
            if params.get("due") == "soon":
                soon = fields.Date.context_today(request.env.user) + timedelta(days=DUE_SOON_DAYS)
                reminders = request.env["kach_vet.reminder"].search(
                    [("state", "in", ("scheduled", "sent")), ("due_date", "<=", soon)])
                domain.append(("id", "in", reminders.animal_id.ids))
            if str(params.get("species_id") or "").isdigit():
                domain.append(("species_id", "=", int(params["species_id"])))
            return page(Animal.search(domain, limit=limit + 1, offset=offset), limit, offset, ser_animal)

        client_uuid = str(body.get("client_uuid") or "")[:36] or False
        if client_uuid:
            saved = Animal.search([("client_uuid", "=", client_uuid), ("partner_id", "=", _partner().id)], limit=1)
            if saved:
                return ser_animal(saved, full=True), 200
        vals = _animal_values(body)
        same = Animal.search([("partner_id", "=", _partner().id), ("species_id", "=", vals["species_id"]),
                              ("name", "=ilike", vals["name"].replace("%", "\\%").replace("_", "\\_")),
                              ("status", "=", "active")], limit=1)
        if same:
            _confirm(body, "You already have a %s called %s. Add another one?" % (same.species_id.name.lower(), same.name))
        weight = Form(body)
        kilos = _number(weight, "weight", 0.01, 2000, "Enter a weight between 0.01 and 2,000 kg.")
        if weight.errors:
            raise invalid(weight.errors)
        lines = _allergy_lines(body)
        animal = Animal.create(dict(vals, partner_id=_partner().id, client_uuid=client_uuid))
        _set_allergies(animal, lines)
        if kilos:
            request.env["kach_vet.health.record"].create({"record_type": "weight", "animal_id": animal.id, "weight": kilos})
        return ser_animal(animal, full=True), 201

    @api_route("/animals/<int:animal_id>", methods=("GET", "PATCH", "DELETE"))
    def animal(self, body, animal_id, **params):
        animal = _animal(animal_id)
        method = request.httprequest.method
        if method == "DELETE":
            animal.write({"active": False, "deleted_on": fields.Datetime.now()})
            return {"ok": True}
        if method == "PATCH":
            vals, lines = _animal_values(body, current=animal), _allergy_lines(body)
            animal.write(vals)
            _set_allergies(animal, lines)
        return ser_animal(animal, full=True)

    @api_route("/animals/<int:animal_id>/restore", methods=("POST",))
    def restore(self, body, animal_id):
        animal = _animal(animal_id, deleted=True)
        animal.write({"active": True, "deleted_on": False})
        return ser_animal(animal, full=True)

    @api_route("/animals/<int:animal_id>/status", methods=("POST",))
    def status(self, body, animal_id):
        animal = _animal(animal_id)
        status = body.get("status")
        if status not in LEFT + ("active",):
            raise invalid({"status": "Choose a status."})
        form = Form(body)
        date = _date(form, "date", default=fields.Date.context_today(request.env.user) if status != "active" else False)
        note = form.text("note", maximum=500) or False
        if form.errors:
            raise invalid(form.errors)
        pending = request.env["kach_vet.reminder"].search(
            [("animal_id", "=", animal.id), ("state", "in", ("scheduled", "sent"))])
        if status != "active" and pending:
            _confirm(body, "This will cancel %s upcoming reminder%s for %s."
                     % (len(pending), "" if len(pending) == 1 else "s", animal.name))
        animal.write({"status": status, "status_date": date, "status_note": note})
        if status != "active":
            pending.sudo().action_cancel()  # sudo: these are the owner's reminders, found under their record rule
        if status == "deceased":
            request.env["kach_vet.health.record"].create(
                {"record_type": "mortality", "animal_id": animal.id, "date": date, "count": 1, "notes": note})
        return ser_animal(animal, full=True)

    @api_route("/animals/<int:animal_id>/photo", methods=("POST",))
    def photo(self, body, animal_id):
        animal = _animal(animal_id)
        data = body.get("image")
        if data:
            try:
                raw = base64.b64decode(str(data), validate=True)
            except ValueError:
                raise invalid({"image": "That file could not be read."})
            if len(raw) > MAX_PHOTO:
                raise ApiError(413, "file_too_large", "That photo is too large.")
            if not (raw.startswith(b"\xff\xd8\xff") or raw.startswith(b"\x89PNG\r\n")):
                raise invalid({"image": "Use a JPEG or PNG photo."})
        animal.write({"image_1920": data or False})
        return ser_animal(animal, full=True)

    @http.route("/app/animal-photo/<int:animal_id>", type="http", auth="public", methods=["GET"])
    @signed_in_file
    def photo_file(self, animal_id, **params):
        animal = request.env["kach_vet.animal"].search([("id", "=", animal_id), ("partner_id", "=", _partner().id)])
        if not animal:
            return request.not_found()
        return request.env["ir.binary"]._get_image_stream_from(animal, "image_512").get_response()

    @api_route("/species/<int:species_id>/products")
    def products(self, body, species_id):
        return [{"id": p.id, "name": p.name} for p in _products(species_id)]

    @api_route("/species/<int:species_id>/symptoms")
    def symptoms(self, body, species_id):
        found = request.env["kach_vet.symptom"].search(["|", ("species_ids", "=", False), ("species_ids", "in", [species_id])])
        return [{"id": x.id, "name": x.name, "emergency": x.emergency} for x in found]

    @api_route("/animals/<int:animal_id>/events", methods=("GET", "POST"), idempotent=True)
    def events(self, body, animal_id, **params):
        animal = _animal(animal_id)
        Record = request.env["kach_vet.health.record"]
        if request.httprequest.method == "GET":
            limit, offset = paging(dict({"limit": 50}, **params))
            domain = [("animal_id", "=", animal.id)]
            if params.get("type"):
                domain.append(("record_type", "=", params["type"]))
            return page(Record.search(domain, limit=limit + 1, offset=offset), limit, offset, ser_event)

        client_uuid = str(body.get("client_uuid") or "")[:36] or False
        if client_uuid:
            saved = Record.search([("client_uuid", "=", client_uuid), ("animal_id", "=", animal.id)], limit=1)
            if saved:
                return ser_event(saved), 200
        vals = _event_values(body, animal.species_id, animal.birth_date, animal.name)
        if vals["record_type"] == "vaccination":
            same = Record.search([("animal_id", "=", animal.id), ("record_type", "=", "vaccination"), ("date", "=", vals["date"])])
            name = (request.env["product.template"].sudo().browse(vals["product_id"]).name  # sudo: product name only
                    if vals["product_id"] else vals["product_free_text"])
            if same.filtered(lambda r: (r.sudo().product_id.name or r.product_free_text or "").lower() == name.lower()):
                when = "today" if vals["date"] == fields.Date.context_today(request.env.user) else "on that day"
                _confirm(body, "You already recorded %s %s. Save again?" % (name, when))
        _weight_check(body, animal, vals["weight"])
        record = Record.create(dict(vals, animal_id=animal.id, client_uuid=client_uuid))
        if record.record_type == "medication" and body.get("remind_doses"):
            _dose_reminders(record)
        return ser_event(record), 201

    @api_route("/events/<int:event_id>", methods=("PATCH", "DELETE"))
    def event(self, body, event_id):
        record = _own_event(event_id)
        if request.httprequest.method == "DELETE":
            record.unlink()
            return {"ok": True}
        animal = record.animal_id
        if not animal:
            raise not_found()
        vals = _event_values(dict(body, type=record.record_type), animal.species_id, animal.birth_date, animal.name)
        _weight_check(body, record.animal_id, vals["weight"])
        record.write(vals)
        return ser_event(record)

    @api_route("/events/<int:event_id>/documents", methods=("POST",), rate=(30, 60))
    def event_documents(self, body, event_id):
        return _upload(_own_event(event_id))

    @api_route("/animals/<int:animal_id>/documents", methods=("GET", "POST"), rate=(30, 60))
    def documents(self, body, animal_id, **params):
        animal = _animal(animal_id)
        if request.httprequest.method == "POST":
            return _upload(animal)
        return [ser_file(a) for a in _files(animal)]

    @api_route("/documents/<int:document_id>", methods=("DELETE",))
    def document(self, body, document_id):
        self._document(document_id).unlink()
        return {"ok": True}

    def _document(self, document_id):
        """An attachment of one of the caller's animals or own records, else 404."""
        # sudo: read only to find what it belongs to; ownership of that record is checked before returning
        attachment = request.env["ir.attachment"].sudo().browse(document_id).exists()
        if attachment and attachment.res_model in ("kach_vet.animal", "kach_vet.health.record", "kach_vet.farm") and not attachment.res_field:
            # reading: the record rules already limit these to the caller's own records and team farms;
            # deleting: only the owner
            domain = [("id", "=", attachment.res_id)]
            if request.httprequest.method == "DELETE":
                domain.append(("partner_id", "=", _partner().id))
            if request.env[attachment.res_model].search_count(domain):
                return attachment
        raise not_found()

    @http.route("/app/document/<int:document_id>", type="http", auth="public", methods=["GET"])
    @signed_in_file
    def document_file(self, document_id, **params):
        try:
            attachment = self._document(document_id)
        except ApiError:
            return request.not_found()
        response = request.env["ir.binary"]._get_stream_from(attachment).get_response()
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
