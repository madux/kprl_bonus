from datetime import datetime, time, timedelta

import pytz
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models

REMINDER_TYPES = [
    ("vaccination", "Vaccination"), ("deworming", "Deworming"), ("medication", "Medication"),
    ("follow_up", "Follow-up consultation"), ("appointment", "Appointment"), ("weighing", "Weighing"),
    ("care", "Care activity"), ("other", "Custom"),
]
REPEATS = [("none", "Never"), ("daily", "Daily"), ("weekly", "Weekly"), ("monthly", "Monthly"), ("every_n", "Every N days")]
SOURCES = [("user", "Owner"), ("programme", "Vaccination programme"), ("vet", "Vet / staff"), ("system", "System")]
OFFSETS = [("remind_at_time", timedelta()), ("remind_1h", timedelta(hours=1)),
           ("remind_1d", timedelta(days=1)), ("remind_3d", timedelta(days=3))]
SMS_TYPES = ("vaccination", "medication")
OPEN = ("scheduled", "sent")
TZ = pytz.timezone("Africa/Lagos")


def _is_quiet(prefs, hour):
    start, end = prefs.quiet_start, prefs.quiet_end
    if not prefs.quiet_on or start == end:
        return False
    return hour >= start or hour < end if start > end else start <= hour < end


class KachVetReminder(models.Model):
    _name = "kach_vet.reminder"
    _description = "Care reminder"
    _order = "due_at, id"

    name = fields.Char(required=True)
    reminder_type = fields.Selection(REMINDER_TYPES, string="Type", required=True, default="care")
    due_date = fields.Date(required=True, index=True)
    due_time = fields.Float("Time", default=7.0, help="Nigeria time.")
    due_at = fields.Datetime("Due at", compute="_compute_due_at", store=True)
    partner_id = fields.Many2one("res.partner", "Owner", required=True, index=True)
    animal_id = fields.Many2one("kach_vet.animal", ondelete="cascade")
    farm_id = fields.Many2one("kach_vet.farm", ondelete="cascade")
    unit_id = fields.Many2one("kach_vet.unit", "Flock / herd", ondelete="cascade")
    product_id = fields.Many2one("product.template", "Product")
    record_id = fields.Many2one("kach_vet.health.record", "From record", ondelete="set null")
    done_record_id = fields.Many2one("kach_vet.health.record", "Saved to history as", ondelete="set null", copy=False)
    consultation_id = fields.Many2one("kach_vet.consultation", ondelete="set null")
    programme_id = fields.Many2one("kach_vet.programme", "From programme", ondelete="set null")
    source = fields.Selection(SOURCES, default="system", required=True)
    note = fields.Text()
    repeat = fields.Selection(REPEATS, default="none", required=True)
    repeat_every = fields.Integer("Every (days)")
    repeat_until = fields.Date("Ends on")
    repeat_left = fields.Integer("Times left", help="Including this one. 0: no limit.")
    anchor_day = fields.Integer(help="Day of month a monthly series keeps to.")
    remind_at_time = fields.Boolean("At the time", default=True)
    remind_1h = fields.Boolean("1 hour before")
    remind_1d = fields.Boolean("1 day before", default=True)
    remind_3d = fields.Boolean("3 days before")
    sms = fields.Boolean("Also send SMS")
    snoozed = fields.Boolean(copy=False)
    state = fields.Selection(
        [("scheduled", "Scheduled"), ("sent", "Sent"), ("done", "Done"), ("skipped", "Skipped"), ("cancelled", "Cancelled")],
        default="scheduled", required=True, index=True, copy=False)
    sent_on = fields.Datetime(readonly=True, copy=False)
    sms_sent_on = fields.Datetime(readonly=True, copy=False)
    done_on = fields.Date(readonly=True, copy=False)
    last_notified_at = fields.Datetime(readonly=True, copy=False)
    next_notify_at = fields.Datetime(compute="_compute_next_notify_at", store=True, index=True)
    staff_alerted = fields.Boolean(copy=False)
    overdue = fields.Boolean(compute="_compute_overdue", search="_search_overdue")

    @api.onchange("animal_id", "farm_id")
    def _onchange_subject(self):
        subject = self.animal_id or self.farm_id
        if subject:
            self.partner_id = subject.partner_id

    @api.depends("due_date", "due_time")
    def _compute_due_at(self):
        for rec in self:
            if not rec.due_date:
                rec.due_at = False
                continue
            minutes = min(max(int(round(rec.due_time * 60)), 0), 24 * 60 - 1)
            local = TZ.localize(datetime.combine(rec.due_date, time(minutes // 60, minutes % 60)))
            rec.due_at = local.astimezone(pytz.utc).replace(tzinfo=None)

    def _kach_vet_after_quiet(self, moment):
        """Nothing is delivered at night, except a medication the user set for a night hour."""
        self.ensure_one()
        prefs = self.partner_id._kach_vet_preference()
        if self.reminder_type == "medication" and _is_quiet(prefs, self.due_time):
            return moment
        local = pytz.utc.localize(moment).astimezone(TZ)
        if not _is_quiet(prefs, local.hour + local.minute / 60):
            return moment
        end = int(round(prefs.quiet_end * 60)) % (24 * 60)
        day = local.date() + timedelta(days=1 if local.hour * 60 + local.minute >= end else 0)
        return TZ.localize(datetime.combine(day, time(end // 60, end % 60))).astimezone(pytz.utc).replace(tzinfo=None)

    @api.depends("due_at", "state", "last_notified_at", "snoozed", "reminder_type", "remind_at_time", "remind_1h",
                 "remind_1d", "remind_3d")
    def _compute_next_notify_at(self):
        for rec in self:
            pending = []
            if rec.state in OPEN and rec.due_at:
                before = [timedelta()] if rec.snoozed else [delta for flag, delta in OFFSETS if rec[flag]]
                pending = [rec._kach_vet_after_quiet(rec.due_at - delta) for delta in before]
                if rec.last_notified_at:
                    pending = [moment for moment in pending if moment > rec.last_notified_at]
            rec.next_notify_at = min(pending) if pending else False

    def write(self, vals):
        # a new due date or time starts the notifications over
        if "due_date" in vals or "due_time" in vals:
            moved = self.filtered(lambda r: ("due_date" in vals and fields.Date.to_date(vals["due_date"]) != r.due_date)
                                  or ("due_time" in vals and vals["due_time"] != r.due_time))
            if moved:
                extra = {"last_notified_at": False, "sms_sent_on": False, "staff_alerted": False,
                         "snoozed": vals.get("snoozed", False)}
                super(KachVetReminder, moved).write(dict(vals, **extra))
                self -= moved
        return super().write(vals) if self else True

    @api.depends("due_date", "state")
    def _compute_overdue(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.overdue = rec.state in OPEN and rec.due_date and rec.due_date < today

    def _search_overdue(self, operator, value):
        today = fields.Date.context_today(self)
        domain = [("state", "in", OPEN), ("due_date", "<", today)]
        positive = (operator == "=" and value) or (operator == "!=" and not value)
        return domain if positive else ["!", "&"] + domain[:1] + domain[1:]

    # ------------------------------------------------------------------ completing and repeating
    def _kach_vet_next_date(self):
        self.ensure_one()
        if self.repeat == "daily":
            return self.due_date + timedelta(days=1)
        if self.repeat == "weekly":
            return self.due_date + timedelta(days=7)
        if self.repeat == "every_n":
            return self.due_date + timedelta(days=max(self.repeat_every, 1))
        if self.repeat == "monthly":  # the 31st falls on the last day of shorter months
            return self.due_date + relativedelta(months=1, day=self.anchor_day or self.due_date.day)
        return None

    def _kach_vet_complete(self, state):
        """Mark done or skipped and, for a repeating reminder, create the next one. Returns the new ones."""
        following = self.browse()
        for rec in self.filtered(lambda r: r.state in OPEN):
            day = rec._kach_vet_next_date()
            rec.write({"state": state, "done_on": fields.Date.context_today(self)})
            if day and rec.repeat_left != 1 and not (rec.repeat_until and day > rec.repeat_until):
                following |= rec.copy({"due_date": day, "snoozed": False, "anchor_day": rec.anchor_day or rec.due_date.day,
                                       "repeat_left": max(rec.repeat_left - 1, 0)})
        return following

    def action_done(self):
        self._kach_vet_complete("done")

    def action_skip(self):
        self._kach_vet_complete("skipped")

    def action_cancel(self):
        self.write({"state": "cancelled"})

    def action_reset(self):
        self.write({"state": "scheduled", "sent_on": False, "done_on": False, "last_notified_at": False})

    def action_send_now(self):
        self._kach_vet_notify()

    # ------------------------------------------------------------------ delivery
    def _kach_vet_when(self):
        self.ensure_one()
        days = (self.due_date - fields.Date.context_today(self.with_context(tz=TZ.zone))).days
        if days < 0:
            return _("overdue")
        if days == 0:
            return _("due today")
        return _("due tomorrow") if days == 1 else _("due in %s days") % days

    def _kach_vet_notify(self):
        grouped = {}
        for rec in self:
            grouped.setdefault((rec.partner_id, rec.unit_id or rec.id), self.browse())
            grouped[(rec.partner_id, rec.unit_id or rec.id)] |= rec
        for (partner, _key), group in grouped.items():
            first = group[0]
            if len(group) > 1:  # many on one day: one alert per flock or herd
                partner._kach_vet_notify(_("%s: %s tasks due") % (first.unit_id.name, len(group)),
                                         ", ".join(group.mapped("name")), first.unit_id, "reminder")
            else:
                text = "%s: %s" % (first.name, first._kach_vet_when())
                partner._kach_vet_notify(text, first.note or "", first, "reminder")
        now = fields.Datetime.now()
        for rec in self.filtered(lambda r: r.sms and r.reminder_type in SMS_TYPES and not r.sms_sent_on
                                 and r.partner_id._kach_vet_preference().reminder_sms):
            if rec.partner_id._kach_vet_sms("%s: %s" % (rec.name, rec._kach_vet_when())):
                rec.sms_sent_on = now
        self.write({"state": "sent", "sent_on": now, "last_notified_at": now})

    def _kach_vet_live(self):
        return (not self.animal_id or (self.animal_id.active and self.animal_id.status == "active")) \
            and (not self.unit_id or self.unit_id.status == "active") \
            and (not self.farm_id or self.farm_id.active)

    @api.model
    def _cron_kach_vet_reminders(self):
        """Every 15 minutes: send what has become due, and tell the vet about overdue follow-ups."""
        due = self.search([("next_notify_at", "<=", fields.Datetime.now())])
        due.filtered(lambda r: r._kach_vet_live())._kach_vet_notify()
        late = self.search([("reminder_type", "=", "follow_up"), ("overdue", "=", True), ("staff_alerted", "=", False),
                            ("consultation_id.vet_id.user_id", "!=", False)])
        for rec in late:
            rec.consultation_id.vet_id.user_id.partner_id._kach_vet_notify(
                _("Follow-up overdue: %s") % rec.consultation_id.name, rec.name, rec.consultation_id, "case")
        late.write({"staff_alerted": True})
