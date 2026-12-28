"""My Farm: farms, flocks and herds, daily records, programmes and the team (plan S10-S14).

Portal users have read access only (their own farms and farms whose team they joined, by record
rule). Every write here first checks the caller's role on the farm and then writes with sudo, so
a direct RPC call cannot get round the roles.
"""
import secrets
from datetime import timedelta

from odoo import fields, http
from odoo.http import request

from .animals import (RESTORE_DAYS, _confirm, _date, _dose_reminders, _event_values, _files, _number, _upload,
                      ser_event, ser_file)
from .base import ApiError, api_route, invalid, not_found, page, paging
from .validators import Form

OWNER, MANAGE, LOG = ("owner",), ("owner", "manager"), ("owner", "manager", "worker")
INVITE_DAYS = 7


def _partner():
    return request.env.user.partner_id


def _role(farm):
    if farm.partner_id == _partner():
        return "owner"
    member = farm.sudo().member_ids.filtered(lambda m: m.partner_id == _partner() and m.state == "active")
    return member[:1].role or None


def _need(farm, roles):
    """The farm was found under the record rule, so the caller may know it exists: a wrong role is 403."""
    if _role(farm) not in roles:
        raise ApiError(403, "forbidden", "Your role on this farm does not allow that. Ask the farm owner.")


def _farm(farm_id, deleted=False):
    domain = [("id", "=", farm_id), "|", ("partner_id", "=", _partner().id), ("member_partner_ids", "in", _partner().id)]
    if deleted:
        domain += [("active", "=", False), ("deleted_on", ">=", fields.Datetime.now() - timedelta(days=RESTORE_DAYS))]
    farm = request.env["kach_vet.farm"].search(domain, limit=1)
    if not farm:
        raise not_found()
    return farm


def _unit(unit_id):
    unit = request.env["kach_vet.unit"].search([("id", "=", unit_id), ("farm_id.active", "=", True)], limit=1)
    if not unit:
        raise not_found()
    return unit


def _today():
    return fields.Date.context_today(request.env.user)


def _choice(form, key, model, label, required=False):
    value = form.body.get(key)
    if value in dict(request.env[model]._fields[key]._description_selection(request.env)):
        return value
    if required:
        form.errors[key] = "Choose %s." % label
    return False


def _whole(form, key, high, label):
    value = _number(form, key, 0, high, "Enter %s from 0 to %s." % (label, format(high, ",")))
    return int(value or 0)


def ser_farm(farm, full=False):
    units = farm.unit_ids.filtered(lambda u: u.status == "active")
    data = {
        "id": farm.id, "name": farm.name, "farm_type": farm.farm_type or None, "town": farm.city or None, "lga": farm.lga or None,
        "state_id": farm.state_id.id or None, "state_name": farm.state_id.sudo().name or None, "role": _role(farm),
        "active_units": len(units), "alive": sum(units.mapped("headcount_current")),
        "species": sorted(set(units.species_id.mapped("name"))),
    }
    if full:
        week, before = _mortality_window(units, 0), _mortality_window(units, 7)
        reminders = request.env["kach_vet.reminder"].sudo().search_count(  # sudo: a count for a farm the caller can see
            [("farm_id", "=", farm.id), ("state", "in", ("scheduled", "sent")), ("due_date", "<=", _today() + timedelta(days=7))])
        visits = farm.record_ids.filtered(lambda r: r.record_type in ("visit", "intervention"))
        data.update({
            "address": farm.street or None, "latitude": farm.latitude or None, "longitude": farm.longitude or None,
            "gps_accuracy": farm.gps_accuracy or None, "housing_type": farm.housing_type or None,
            "water_source": farm.water_source or None, "staff_count": farm.staff_count or None,
            "size_hectares": farm.size_hectares or None, "species_id": farm.species_id.id or None,
            "mortality_week": week, "mortality_previous_week": before, "tasks_due": reminders,
            "units": [ser_unit(u) for u in farm.unit_ids],
            "visits": [dict(ser_event(v), recorded_by=v.sudo().done_by_id.name or None) for v in visits],
            "files": [ser_file(a) for a in _files(farm)],
        })
    return data


def _mortality_window(units, days_ago):
    """Deaths as a percentage of birds alive, over the 7 days ending `days_ago` days back."""
    end = _today() - timedelta(days=days_ago)
    start = end - timedelta(days=6)
    dead = sum(units.daily_ids.filtered(lambda d: start <= d.date <= end).mapped("mortality"))
    base = sum(units.mapped("headcount_current")) + dead
    return round(dead * 100.0 / base, 2) if base else None


def mine_farms(partner):
    """Flocks on the person's own farms and on farms they help on."""
    return ["|", ("farm_id.partner_id", "=", partner.id), ("farm_id.member_partner_ids", "in", partner.id)]


def ser_unit(unit):
    today = _today()
    return {
        "id": unit.id, "farm_id": unit.farm_id.id, "farm_name": unit.farm_id.name, "name": unit.name,
        "species_id": unit.species_id.id, "species_name": unit.species_id.name, "species_kind": unit.species_id.kind,
        "breed_id": unit.breed_id.id or None, "breed_name": unit.breed_id.name or None,
        "purpose": unit.purpose or None, "production_stage": unit.production_stage or None,
        "house_label": unit.house_label or None, "start_date": unit.start_date or None,
        "age_at_start_days": unit.age_at_start_days, "age_days": unit._kach_vet_age_days(),
        "initial_count": unit.initial_count, "alive": unit.headcount_current, "mortality_rate": round(unit.mortality_rate, 2),
        "status": unit.status, "supplier": unit.supplier or None, "feed_brand": unit.feed_brand or None,
        "logged_today": bool(unit.daily_ids.filtered(lambda d: d.date == today)), "role": _role(unit.farm_id),
    }


def ser_day(day):
    return {key: day[key] or 0 for key in ("mortality", "culls", "sold", "added", "feed_kg", "water_litres",
                                           "eggs_collected", "eggs_cracked", "avg_weight_g", "weighed_count")} | {
        "id": day.id, "date": day.date, "mortality_cause": day.mortality_cause or None, "notes": day.notes or None,
        "logged_by": day.sudo().logged_by_id.name or None,  # sudo: the name of a team mate on a visible farm
    }


def _farm_values(body, current=None):
    form = Form(body)
    sent = lambda key: current is None or key in body
    vals = {}
    for key, field, size, label, required in (("name", "name", 80, "farm name", True), ("town", "city", 80, "town", False),
                                              ("lga", "lga", 80, "LGA", True), ("address", "street", 200, "address", False)):
        if sent(key):
            vals[field] = form.text(key, required=required, maximum=size, label=label) or False
    if sent("farm_type"):
        vals["farm_type"] = _choice(form, "farm_type", "kach_vet.farm", "a farm type", required=True)
    if sent("state_id"):
        state = request.env["res.country.state"].sudo().search(  # sudo: public reference list
            [("id", "=", body.get("state_id") if isinstance(body.get("state_id"), int) else 0), ("country_id.code", "=", "NG")])
        if not state:
            form.errors["state_id"] = "Choose a state."
        vals.update(state_id=state.id, country_id=state.country_id.id)
    for key in ("housing_type", "water_source"):
        if sent(key):
            vals[key] = _choice(form, key, "kach_vet.farm", key)
    if sent("species_id"):
        vals["species_id"] = request.env["kach_vet.species"].browse(
            body.get("species_id") if isinstance(body.get("species_id"), int) else 0).exists().id
    if sent("staff_count"):
        vals["staff_count"] = _whole(form, "staff_count", 10000, "a number")
    if sent("size_hectares"):
        vals["size_hectares"] = _number(form, "size_hectares", 0, 100000, "Enter a size in hectares.") or 0.0
    if "latitude" in body:
        vals["latitude"] = _number(form, "latitude", -90, 90, "That location is not valid.") or 0.0
        vals["longitude"] = _number(form, "longitude", -180, 180, "That location is not valid.") or 0.0
        vals["gps_accuracy"] = _number(form, "gps_accuracy", 0, 100000, "That location is not valid.") or 0.0
    if form.errors:
        raise invalid(form.errors)
    return vals


def _unit_values(body, current=None):
    form = Form(body)
    sent = lambda key: current is None or key in body
    vals = {}
    for key, size in (("name", 80), ("house_label", 40), ("supplier", 80), ("feed_brand", 80)):
        if sent(key):
            vals[key] = form.text(key, required=key == "name", maximum=size, label=key) or False
    if sent("species_id"):
        species = request.env["kach_vet.species"].browse(body.get("species_id") if isinstance(body.get("species_id"), int) else 0).exists()
        if not species:
            form.errors["species_id"] = "Choose a species."
        vals["species_id"] = species.id
    if sent("breed_id"):
        breed = request.env["kach_vet.breed"].browse(body.get("breed_id") if isinstance(body.get("breed_id"), int) else 0).exists()
        species_id = vals.get("species_id") or current.species_id.id
        vals["breed_id"] = breed.id if breed and breed.species_id.id == species_id else False
    for key in ("purpose", "production_stage"):
        if sent(key):
            vals[key] = _choice(form, key, "kach_vet.unit", key)
    if sent("start_date"):
        start = _date(form, "start_date", default=_today())
        if start < _today() - timedelta(days=3 * 365):
            form.errors["start_date"] = "Enter a date within the last 3 years."
        vals["start_date"] = start
    if sent("age_at_start_days"):
        vals["age_at_start_days"] = _whole(form, "age_at_start_days", 3650, "an age in days")
    if sent("initial_count"):
        count = _number(form, "initial_count", 1, 500000, "Enter a number from 1 to 500,000.")
        if not count and "initial_count" not in form.errors:
            form.errors["initial_count"] = "Enter the number placed."
        vals["initial_count"] = int(count or 0)
    if form.errors:
        raise invalid(form.errors)
    return vals


def _day_values(body, unit, existing):
    form = Form(body)
    date = _date(form, "date", default=_today())
    if unit.start_date and date < unit.start_date:
        form.errors["date"] = "This is before the flock arrived."
    vals = {"date": date}
    for key in ("mortality", "culls", "sold", "added", "eggs_collected", "eggs_cracked", "weighed_count"):
        vals[key] = _whole(form, key, 1000000, "a number")
    for key, high in (("feed_kg", 1000000), ("water_litres", 10000000), ("avg_weight_g", 2000000)):
        vals[key] = _number(form, key, 0, high, "Enter a number of 0 or more.") or 0.0
    vals["mortality_cause"] = _choice(form, "mortality_cause", "kach_vet.farm.record", "a cause") if vals["mortality"] else False
    vals["notes"] = form.text("notes", maximum=1000) or False
    if form.errors:
        raise invalid(form.errors)
    alive = unit.headcount_current
    if existing:  # editing: put the day's old numbers back first
        alive += existing.mortality + existing.culls + existing.sold - existing.added
    lost = vals["mortality"] + vals["culls"] + vals["sold"]
    if lost > alive + vals["added"]:
        raise invalid({"mortality": "%s has %s animals. Deaths, culls and sold add up to %s." % (unit.name, format(alive, ","), format(lost, ","))})
    if unit.purpose == "layer" and vals["eggs_collected"] > alive * 1.05:
        raise invalid({"eggs_collected": "That is more eggs than the %s hens can lay." % format(alive, ",")})
    return vals, alive


def _mortality_alert(unit, day, alive_before):
    """Plan S14: thresholds are KPRL settings."""
    if not day.mortality or not alive_before:
        return None
    params = request.env["ir.config_parameter"].sudo()  # sudo: two public thresholds
    poultry = unit.species_id.kind == "poultry"
    limit = float(params.get_param("kach_vet.mortality_alert_poultry" if poultry else "kach_vet.mortality_alert_other", 0.5 if poultry else 1.0))
    factor = float(params.get_param("kach_vet.mortality_alert_average_factor", 2.0))
    week = unit.daily_ids.filtered(lambda d: day.date - timedelta(days=7) <= d.date < day.date)
    average = sum(week.mapped("mortality")) / len(week) if week else 0.0
    percent = day.mortality * 100.0 / alive_before
    if percent > limit or (average and day.mortality > factor * average):
        return {"deaths": day.mortality, "percent": round(percent, 1)}
    return None


class FarmController(http.Controller):

    @api_route("/states", auth="public")
    def states(self, body):
        states = request.env["res.country.state"].sudo().search([("country_id.code", "=", "NG")], order="name")  # sudo: public list
        return [{"id": s.id, "name": s.name} for s in states]

    @api_route("/farms", methods=("GET", "POST"), idempotent=True)
    def farms(self, body, **params):
        Farm = request.env["kach_vet.farm"]
        mine = ["|", ("partner_id", "=", _partner().id), ("member_partner_ids", "in", _partner().id)]
        if request.httprequest.method == "GET":
            limit, offset = paging(params)
            return page(Farm.search(mine, limit=limit + 1, offset=offset, order="name"), limit, offset, ser_farm)
        client_uuid = str(body.get("client_uuid") or "")[:36] or False
        if client_uuid:
            saved = Farm.search(mine + [("client_uuid", "=", client_uuid)], limit=1)
            if saved:
                return ser_farm(saved, full=True), 200
        vals = _farm_values(body)
        farm = Farm.sudo().create(dict(vals, partner_id=_partner().id, client_uuid=client_uuid))  # sudo: see module docstring
        return ser_farm(farm.sudo(False), full=True), 201

    @api_route("/farms/<int:farm_id>", methods=("GET", "PATCH", "DELETE"))
    def farm(self, body, farm_id, **params):
        farm = _farm(farm_id)
        method = request.httprequest.method
        if method == "DELETE":
            _need(farm, OWNER)
            farm.sudo().write({"active": False, "deleted_on": fields.Datetime.now()})
            return {"ok": True}
        if method == "PATCH":
            _need(farm, MANAGE)
            farm.sudo().write(_farm_values(body, current=farm))
        return ser_farm(farm, full=True)

    @api_route("/farms/<int:farm_id>/restore", methods=("POST",))
    def restore(self, body, farm_id):
        farm = _farm(farm_id, deleted=True)
        _need(farm, OWNER)
        farm.sudo().write({"active": True, "deleted_on": False})
        return ser_farm(farm, full=True)

    @api_route("/farms/<int:farm_id>/documents", methods=("POST",), rate=(30, 60))
    def farm_documents(self, body, farm_id):
        farm = _farm(farm_id)
        _need(farm, MANAGE)
        return _upload(farm)

    @api_route("/farms/<int:farm_id>/units", methods=("POST",), idempotent=True)
    def units(self, body, farm_id):
        farm = _farm(farm_id)
        _need(farm, MANAGE)
        Unit = request.env["kach_vet.unit"]
        client_uuid = str(body.get("client_uuid") or "")[:36] or False
        if client_uuid:
            saved = Unit.search([("client_uuid", "=", client_uuid), ("farm_id", "=", farm.id)], limit=1)
            if saved:
                return ser_unit(saved), 200
        unit = Unit.sudo().create(dict(_unit_values(body), farm_id=farm.id, client_uuid=client_uuid))  # sudo: role checked
        return ser_unit(unit.sudo(False)), 201

    @api_route("/units/<int:unit_id>", methods=("GET", "PATCH"))
    def unit(self, body, unit_id, **params):
        unit = _unit(unit_id)
        if request.httprequest.method == "PATCH":
            _need(unit.farm_id, MANAGE)
            unit.sudo().write(_unit_values(body, current=unit))
        return ser_unit(unit)

    @api_route("/units/<int:unit_id>/close", methods=("POST",))
    def close(self, body, unit_id):
        unit = _unit(unit_id)
        _need(unit.farm_id, MANAGE)
        reason = body.get("reason")
        if reason not in ("sold", "disease", "moved", "other"):
            raise invalid({"reason": "Choose why you are closing it."})
        pending = request.env["kach_vet.reminder"].sudo().search([("unit_id", "=", unit.id), ("state", "in", ("scheduled", "sent"))])
        if pending:
            _confirm(body, "This will cancel %s upcoming reminders for %s." % (len(pending), unit.name))
        unit.sudo().write({"status": "closed", "close_reason": reason, "close_date": _today()})
        pending.action_cancel()
        return ser_unit(unit)

    @api_route("/units/<int:unit_id>/records", methods=("GET", "POST"))
    def records(self, body, unit_id, **params):
        unit = _unit(unit_id)
        Day = request.env["kach_vet.farm.record"]
        if request.httprequest.method == "GET":
            if params.get("date"):
                day = Day.search([("unit_id", "=", unit.id), ("date", "=", params["date"][:10])], limit=1)
                return ser_day(day) if day else None
            limit, offset = paging(dict({"limit": 31}, **params))
            return page(Day.search([("unit_id", "=", unit.id)], limit=limit + 1, offset=offset), limit, offset, ser_day)
        _need(unit.farm_id, LOG)
        if unit.status != "active":
            raise ApiError(422, "business_rule", "This flock is closed.")
        form = Form(body)
        date = _date(form, "date", default=_today())
        if form.errors:
            raise invalid(form.errors)
        existing = Day.search([("unit_id", "=", unit.id), ("date", "=", date)], limit=1)
        vals, alive = _day_values(body, unit, existing)
        if vals["feed_kg"]:
            week = unit.daily_ids.filtered(lambda d: d.feed_kg and date - timedelta(days=7) <= d.date < date)
            usual = sum(week.mapped("feed_kg")) / len(week) if week else 0.0
            if usual and vals["feed_kg"] > 3 * usual:
                _confirm(body, "Is %g kg right? You usually log about %g kg." % (vals["feed_kg"], round(usual)))
        if existing:
            existing.sudo().write(vals)  # sudo: role checked above
            day = existing
        else:
            day = Day.sudo().create(dict(vals, unit_id=unit.id, logged_by_id=_partner().id)).sudo(False)
        others = unit.farm_id.unit_ids.filtered(lambda u: u.status == "active" and u != unit and not u.daily_ids.filtered(lambda d: d.date == date))
        return dict(ser_day(day), alert=_mortality_alert(unit, day, alive), alive=unit.headcount_current,
                    next_unit_id=others[:1].id or None), 200 if existing else 201

    @api_route("/units/<int:unit_id>/stats")
    def stats(self, body, unit_id, **params):
        unit = _unit(unit_id)
        span = {"7": 7, "30": 30}.get(params.get("days"), 0)
        days = unit.daily_ids.sorted("date")
        if span:
            days = days.filtered(lambda d: d.date > _today() - timedelta(days=span))
        week = unit.daily_ids.filtered(lambda d: d.date > _today() - timedelta(days=7))
        feed = sum(days.mapped("feed_kg"))
        data = {"alive": unit.headcount_current, "mortality_rate": round(unit.mortality_rate, 2),
                "mortality_week": sum(week.mapped("mortality")), "feed_kg": feed or None,
                "feed_per_bird_kg": round(feed / unit.headcount_current, 2) if feed and unit.headcount_current else None,
                "avg_weight_g": None, "fcr": None, "laying_today": None, "laying_week": None, "eggs_week": None,
                "series": [{"date": d.date, "mortality": d.mortality, "eggs": d.eggs_collected, "weight_g": d.avg_weight_g}
                           for d in days]}
        weighed = unit.daily_ids.filtered("avg_weight_g").sorted("date")
        if weighed:
            data["avg_weight_g"] = weighed[-1].avg_weight_g
        if unit.purpose == "broiler" and len(weighed) > 1:
            gain = (weighed[-1].avg_weight_g - weighed[0].avg_weight_g) / 1000.0 * unit.headcount_current
            eaten = sum(unit.daily_ids.filtered(lambda d: weighed[0].date < d.date <= weighed[-1].date).mapped("feed_kg"))
            data["fcr"] = round(eaten / gain, 2) if gain > 0 and eaten else None
        if unit.purpose == "layer" and unit.headcount_current:
            laid = week.filtered("eggs_collected")
            today = laid.filtered(lambda d: d.date == _today())
            if today:
                data["laying_today"] = round(today.eggs_collected * 100.0 / unit.headcount_current, 1)
            if laid:
                data["laying_week"] = round(sum(laid.mapped("eggs_collected")) * 100.0 / len(laid) / unit.headcount_current, 1)
                data["eggs_week"] = sum(laid.mapped("eggs_collected"))
        return data

    @api_route("/units/<int:unit_id>/events", methods=("GET", "POST"), idempotent=True)
    def unit_events(self, body, unit_id, **params):
        unit = _unit(unit_id)
        Record = request.env["kach_vet.health.record"]
        if request.httprequest.method == "GET":
            limit, offset = paging(dict({"limit": 50}, **params))
            return page(Record.search([("unit_id", "=", unit.id)], limit=limit + 1, offset=offset), limit, offset, ser_event)
        _need(unit.farm_id, LOG)
        born = unit.start_date - timedelta(days=unit.age_at_start_days) if unit.start_date else None
        vals = _event_values(body, unit.species_id, born, unit.name)
        # sudo: a team member records for the owner's farm; role checked above
        record = Record.sudo().create(dict(vals, unit_id=unit.id, farm_id=unit.farm_id.id, source="user"))
        if record.record_type == "medication" and body.get("remind_doses"):
            _dose_reminders(record)
        return ser_event(record.sudo(False)), 201

    @api_route("/programmes")
    def programmes(self, body, **params):
        species = int(params["species"]) if str(params.get("species") or "").isdigit() else 0
        domain = [("state", "=", "approved"), ("species_id", "=", species), ("purpose", "in", [False, params.get("purpose") or False])]
        return [{"id": p.id, "name": p.name,
                 "lines": [{"id": line.id, "day_of_age": line.day_of_age, "name": line.name, "route": line.route or None}
                           for line in p.line_ids]}
                for p in request.env["kach_vet.programme"].search(domain)]

    @api_route("/units/<int:unit_id>/apply-programme", methods=("POST",))
    def apply_programme(self, body, unit_id):
        unit = _unit(unit_id)
        _need(unit.farm_id, MANAGE)
        programme = request.env["kach_vet.programme"].search(
            [("id", "=", body.get("programme_id") if isinstance(body.get("programme_id"), int) else 0),
             ("state", "=", "approved"), ("species_id", "=", unit.species_id.id)])
        if not programme or not unit.start_date:
            raise invalid({"programme_id": "Choose a programme for this species."})
        done = set(body.get("done_line_ids") or [])
        today, created = _today(), 0
        for line in programme.line_ids:
            when = line._kach_vet_date(unit)
            if line.id in done and when <= today:
                request.env["kach_vet.health.record"].sudo().create({  # sudo: role checked above
                    "record_type": "vaccination", "unit_id": unit.id, "farm_id": unit.farm_id.id, "date": when,
                    "product_free_text": line.name, "source": "user", "notes": programme.name})
            elif when >= today and body.get("reminders", True):
                request.env["kach_vet.reminder"].sudo().create({
                    "name": "%s · %s" % (line.name, unit.name), "reminder_type": "vaccination", "due_date": when,
                    "partner_id": unit.farm_id.partner_id.id, "farm_id": unit.farm_id.id, "unit_id": unit.id,
                    "source": "programme", "programme_id": programme.id, "note": line.notes or False})
                created += 1
        return {"reminders": created}

    @api_route("/farms/<int:farm_id>/members", methods=("GET", "POST"), rate=(20, 3600))
    def members(self, body, farm_id):
        farm = _farm(farm_id)
        Member = request.env["kach_vet.farm.member"]
        unsent = None
        if request.httprequest.method == "POST":
            _need(farm, MANAGE)
            form = Form(body)
            phone = form.phone()
            role = body.get("role")
            if role not in ("manager", "worker", "viewer"):
                form.errors["role"] = "Choose a role."
            if form.errors:
                raise invalid(form.errors)
            if Member.search_count([("farm_id", "=", farm.id), ("phone", "=", phone)]):
                raise ApiError(409, "conflict", "That number is already on the team.")
            token = secrets.token_urlsafe(24)
            member = Member.sudo().create({"farm_id": farm.id, "phone": phone, "role": role, "token": token,  # sudo: role checked
                                  "expires": fields.Datetime.now() + timedelta(days=INVITE_DAYS)})
            if not self._send_invite(farm, phone, token):
                unsent = member.id
        owner = farm.sudo().partner_id  # sudo: names of the team of a visible farm
        rows = [{"id": None, "name": owner.name, "phone": _mask(owner.kach_vet_phone), "role": "owner", "state": "active"}]
        rows += [{"id": m.id, "name": m.sudo().partner_id.name or None, "phone": _mask(m.phone), "role": m.role, "state": m.state}
                 for m in Member.search([("farm_id", "=", farm.id)])]
        for row in rows:
            if unsent and row["id"] == unsent:
                row["sms_failed"] = True
        return rows

    def _send_invite(self, farm, phone, token):
        url = "%s/app/farm-invites/%s" % (request.httprequest.host_url.rstrip("/"), token)
        text = "You've been invited to %s on KachCare. Open %s (valid %s days)." % (farm.name, url, INVITE_DAYS)
        sms = request.env["sms.sms"].sudo().create({"number": phone, "body": text})  # sudo: system message
        sms.send(raise_exception=False)
        return not (sms.exists() and sms.state == "error")

    @api_route("/members/<int:member_id>", methods=("PATCH", "DELETE"))
    def member(self, body, member_id):
        member = request.env["kach_vet.farm.member"].search([("id", "=", member_id)])
        if not member:
            raise not_found()
        leaving = request.httprequest.method == "DELETE" and member.partner_id == _partner()
        if not leaving:
            _need(member.farm_id, MANAGE)
        if request.httprequest.method == "DELETE":
            member.sudo().unlink()
        elif body.get("role") in ("manager", "worker", "viewer"):
            member.sudo().write({"role": body["role"]})
        else:
            raise invalid({"role": "Choose a role."})
        return {"ok": True}

    @api_route("/farm-invites/<string:token>/accept", methods=("POST",), rate=(10, 3600))
    def accept(self, body, token):
        # sudo: the invited person cannot see the farm yet; the secret token and their own phone number prove the invite
        member = request.env["kach_vet.farm.member"].sudo().search(
            [("token", "=", token[:64]), ("state", "=", "invited"), ("expires", ">", fields.Datetime.now())], limit=1)
        if not member:
            raise ApiError(404, "not_found", "This invitation has expired. Ask for a new one.")
        if member.phone != _partner().kach_vet_phone:
            raise ApiError(403, "forbidden", "This invitation was sent to a different phone number.")
        member.write({"state": "active", "partner_id": _partner().id, "token": False})
        return {"farm_id": member.farm_id.id}


def _mask(phone):
    return "%s *** %s" % (phone[:4], phone[-4:]) if phone else None
