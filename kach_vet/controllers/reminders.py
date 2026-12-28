"""Reminders and the notification inbox (plan S15, S16, S24). Writes go through sudo after ownership checks."""
from datetime import datetime, timedelta

from odoo import fields, http
from odoo.http import request

from ..models.kach_vet_reminder import OFFSETS, OPEN, REMINDER_TYPES, REPEATS, SMS_TYPES, TZ
from .base import ApiError, api_route, invalid, not_found, page, paging
from .farms import LOG, _need, _unit
from .validators import Form

HISTORY_TYPES = ("vaccination", "deworming", "medication")


def _today():
    return datetime.now(TZ).date()


def _me():
    return request.env.user.partner_id


def _mine(reminder_id):
    """The record rule limits portal users; staff using the app are limited here."""
    reminder = request.env["kach_vet.reminder"].search([("id", "=", reminder_id), ("partner_id", "=", _me().id)])
    if not reminder:
        raise not_found()
    return reminder.sudo()  # sudo: owners only read reminders directly; every change is validated here


def _clock(value):
    return "%02d:%02d" % divmod(int(round(value * 60)), 60)


def _siblings(reminder):
    """Other open reminders from the same programme or vet record."""
    if reminder.programme_id:
        domain = [("programme_id", "=", reminder.programme_id.id), ("unit_id", "=", reminder.unit_id.id)]
    elif reminder.source == "vet" and reminder.record_id:
        domain = [("record_id", "=", reminder.record_id.id)]
    else:
        return reminder.browse()
    return reminder.search(domain + [("id", "!=", reminder.id), ("state", "in", OPEN), ("due_date", ">=", reminder.due_date)])


def ser_reminder(reminder, full=False):
    reminder = reminder.sudo()
    data = {
        "id": reminder.id, "name": reminder.name, "type": reminder.reminder_type, "date": reminder.due_date,
        "time": _clock(reminder.due_time), "state": reminder.state,
        "overdue": reminder.state in OPEN and reminder.due_date < _today(),
        "repeat": reminder.repeat, "animal_id": reminder.animal_id.id or None, "unit_id": reminder.unit_id.id or None,
        "subject": reminder.animal_id.name or reminder.unit_id.name or reminder.farm_id.name or None,
        "can_save_history": reminder.reminder_type in HISTORY_TYPES and bool(reminder.animal_id or reminder.unit_id),
    }
    if full:
        data.update({
            "repeat_every": reminder.repeat_every or None, "repeat_until": reminder.repeat_until or None,
            "repeat_times": reminder.repeat_left or None, "sms": reminder.sms, "note": reminder.note or None,
            "source": reminder.source, "source_label": reminder.programme_id.name or None,
            "series": len(_siblings(reminder)), "updated": str(reminder.write_date),
            **{flag: reminder[flag] for flag, _delta in OFFSETS},
        })
    return data


def _subject(body):
    """The animal or flock a reminder is for, checked against what the caller can see."""
    values = {"animal_id": False, "unit_id": False, "farm_id": False}
    if body.get("animal_id"):
        animal = request.env["kach_vet.animal"].search(
            [("id", "=", body["animal_id"] if isinstance(body["animal_id"], int) else 0), ("partner_id", "=", _me().id)])
        if not animal:
            raise invalid({"animal_id": "Choose one of your animals."})
        values["animal_id"] = animal.id
    elif body.get("unit_id"):
        unit = _unit(body["unit_id"] if isinstance(body["unit_id"], int) else 0)
        _need(unit.farm_id, LOG)
        values.update(unit_id=unit.id, farm_id=unit.farm_id.id)
    return values


def _values(body, current=None):
    """Validate the reminder form. With `current`, only a change of date is held to "not in the past"."""
    form = Form(body)
    kind = body.get("type")
    if kind not in dict(REMINDER_TYPES):
        form.errors["type"] = "Choose a type."
    name = form.text("name", maximum=160)
    if not name and "name" not in form.errors:
        form.errors["name"] = "Give the reminder a title."
    date = None
    try:
        date = fields.Date.to_date(str(body.get("date") or "")[:10])
    except ValueError:
        pass
    if not date:
        form.errors["date"] = "Choose a date."
    elif date < _today() and not (current and current.due_date == date):
        form.errors["date"] = "Choose today or a later date."
    try:
        hours, minutes = str(body.get("time") or "07:00").split(":")[:2]
        clock = int(hours) + int(minutes) / 60.0
        if not 0 <= clock < 24:
            raise ValueError
    except ValueError:
        form.errors["time"], clock = "Choose a time.", 7.0
    repeat = body.get("repeat") or "none"
    if repeat not in dict(REPEATS):
        form.errors["repeat"] = "Choose how often it repeats."

    def whole(key, low, high):
        raw = body.get(key)
        if raw in (None, "", 0):
            return 0
        if str(raw).isdigit() and low <= int(raw) <= high:
            return int(raw)
        form.errors[key] = "Enter a number from %s to %s." % (low, high)
        return 0

    every = whole("repeat_every", 1, 365) if repeat == "every_n" else 0
    if repeat == "every_n" and not every and "repeat_every" not in form.errors:
        form.errors["repeat_every"] = "Enter the number of days."
    times = whole("repeat_times", 1, 99) if repeat != "none" else 0
    until = False
    if repeat != "none" and body.get("repeat_until"):
        try:
            until = fields.Date.to_date(str(body["repeat_until"])[:10])
        except ValueError:
            form.errors["repeat_until"] = "Choose a date."
        if until and date and until < date:
            form.errors["repeat_until"] = "The end date is before the first one."
    note = form.text("note", maximum=1000)
    if form.errors:
        raise invalid(form.errors)
    values = {"reminder_type": kind, "name": name, "due_date": date, "due_time": clock, "repeat": repeat,
              "repeat_every": every, "repeat_left": times, "repeat_until": until, "note": note or False,
              "sms": bool(body.get("sms")) and kind in SMS_TYPES}
    values.update({flag: bool(body.get(flag)) for flag, _delta in OFFSETS})
    if current is None or current.due_date != date:
        values["anchor_day"] = date.day
    return values


class KachVetRemindersApi(http.Controller):

    @api_route("/reminders", methods=("GET", "POST"), idempotent=True)
    def reminders(self, body, **params):
        Reminder = request.env["kach_vet.reminder"]
        if request.httprequest.method == "POST":
            vals = dict(_values(body), **_subject(body))
            reminder = Reminder.sudo().create(dict(vals, partner_id=_me().id, source="user"))  # sudo: validated above
            return ser_reminder(reminder, full=True), 201
        limit, offset = paging(dict({"limit": 50}, **params))
        mine = [("partner_id", "=", _me().id)]
        for key in ("animal_id", "unit_id"):
            if str(params.get(key) or "").isdigit():
                mine.append((key, "=", int(params[key])))
        if params.get("type") in dict(REMINDER_TYPES):
            mine.append(("reminder_type", "=", params["type"]))
        today = _today()
        late = [("state", "in", OPEN), ("due_date", "<", today)]
        tab = params.get("tab")
        if tab == "done":
            domain, order = [("state", "in", ("done", "skipped"))], "due_at desc, id desc"
        else:
            domain, order = late if tab == "overdue" else [("state", "in", OPEN), ("due_date", ">=", today)], "due_at, id"
        rows = Reminder.search(mine + domain, order=order, limit=limit + 1, offset=offset)
        data = page(rows, limit, offset, ser_reminder)
        data["overdue_count"] = Reminder.search_count([("partner_id", "=", _me().id)] + late)
        data["today"] = today
        return data

    @api_route("/reminders/subjects")
    def subjects(self, body, **params):
        animals = request.env["kach_vet.animal"].search([("partner_id", "=", _me().id), ("status", "=", "active")])
        units = request.env["kach_vet.unit"].search([("status", "=", "active"), "|", ("farm_id.partner_id", "=", _me().id),
                                                     ("farm_id.member_partner_ids", "in", _me().id)])
        return {"animals": [{"id": a.id, "name": a.name, "species_id": a.species_id.id} for a in animals],
                "units": [{"id": u.id, "name": u.name, "species_id": u.species_id.id} for u in units]}

    @api_route("/reminders/<int:reminder_id>", methods=("GET", "PATCH", "DELETE"))
    def reminder(self, body, reminder_id, **params):
        reminder = _mine(reminder_id)
        method = request.httprequest.method
        if method == "DELETE":
            reminder.action_cancel()
            return {"ok": True}
        if method == "PATCH":
            if body.get("updated") and body["updated"] != str(reminder.write_date):
                raise ApiError(409, "conflict", "Updated on another device. Reload to see the latest.")
            if reminder.state not in OPEN:
                raise ApiError(409, "conflict", "This reminder is already closed.")
            vals = _values(body, reminder)
            if reminder.source in ("user", "system"):
                vals.update(_subject(body))
            elif body.get("scope") == "future":
                shared = {k: vals[k] for k in ("due_time", "note", "sms", *[flag for flag, _delta in OFFSETS])}
                _siblings(reminder).write(shared)
            reminder.write(vals)
        return ser_reminder(reminder, full=True)

    @api_route("/reminders/<int:reminder_id>/<string:action>", methods=("POST",), idempotent=True)
    def act(self, body, reminder_id, action, **params):
        reminder = _mine(reminder_id)
        if action not in ("done", "skip", "snooze"):
            raise not_found()
        if reminder.state not in OPEN:
            raise ApiError(409, "conflict", "This reminder is already closed.")
        if action == "snooze":
            reminder.write(dict(self._snooze(body), snoozed=True, state="scheduled", last_notified_at=False))
            return {"reminder": ser_reminder(reminder, full=True)}
        if action == "done" and body.get("save_history") and ser_reminder(reminder)["can_save_history"]:
            reminder.done_record_id = self._history(reminder)
        following = reminder._kach_vet_complete("done" if action == "done" else "skipped")
        return {"reminder": ser_reminder(reminder, full=True), "next_date": following[:1].due_date or None}

    def _snooze(self, body):
        now = datetime.now(TZ)
        option = body.get("option")
        if option == "1h":
            later = now + timedelta(hours=1)
            day, clock = later.date(), later.hour + later.minute / 60.0
        elif option == "tomorrow":
            day, clock = now.date() + timedelta(days=1), 7.0
        elif option == "3days":
            day, clock = now.date() + timedelta(days=3), 7.0
        else:
            try:
                day, clock = fields.Date.to_date(str(body.get("date") or "")[:10]), 7.0
            except ValueError:
                day = None
            if not day or day <= now.date():
                raise invalid({"date": "Choose a later date."})
        return {"due_date": day, "due_time": clock}

    def _history(self, reminder):
        if reminder.unit_id:
            _need(_unit(reminder.unit_id.id).farm_id, LOG)
        return request.env["kach_vet.health.record"].sudo().create({  # sudo: the caller's own reminder, checked above
            "record_type": reminder.reminder_type, "date": _today(), "source": "user",
            "animal_id": reminder.animal_id.id, "farm_id": reminder.farm_id.id, "unit_id": reminder.unit_id.id,
            "product_id": reminder.product_id.id,
            "product_free_text": False if reminder.product_id else reminder.name.split(" · ")[0],
        })

    @api_route("/notifications")
    def notifications(self, body, **params):
        limit, offset = paging(params)
        Notification, domain = request.env["res.users"]._kach_vet_alerts()
        rows = Notification.search(domain, order="id desc", limit=limit + 1, offset=offset)
        return page(rows, limit, offset, lambda n: n.mail_message_id._kach_vet_data(n))

    @api_route("/notifications/unread-count", rate=(300, 60))
    def unread_count(self, body, **params):
        Notification, domain = request.env["res.users"]._kach_vet_alerts(unread_only=True)
        return {"count": Notification.search_count(domain)}

    @api_route("/notifications/read", methods=("POST",))
    def read(self, body, **params):
        ids = body.get("ids")
        if not body.get("all") and not (isinstance(ids, list) and all(isinstance(i, int) for i in ids)):
            raise invalid({"ids": "Say which notifications."})
        request.env["res.users"].kach_vet_bell_read(None if body.get("all") else ids)
        return {"ok": True}
