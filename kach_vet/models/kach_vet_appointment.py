"""Appointments (plan "Phase 2"): professionals set weekly hours, Odoo lays out bookable times,
customers book one. A time with a fee is held while the customer pays."""
import logging
from datetime import datetime, time, timedelta

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .kach_vet_reminder import TZ

_logger = logging.getLogger(__name__)
TYPES = [("phone", "Phone call"), ("video", "Video call"), ("visit", "Farm visit")]
WEEKDAYS = [("0", "Monday"), ("1", "Tuesday"), ("2", "Wednesday"), ("3", "Thursday"), ("4", "Friday"),
            ("5", "Saturday"), ("6", "Sunday")]
# states that keep a time taken
TAKEN = ("pending", "booked", "done")
NOTICE_HOURS = 2  # booking and cancelling both close this long before the start
HOLD_MINUTES = 30
WEEKS_AHEAD = 4


def local(moment):
    return pytz.utc.localize(moment).astimezone(TZ)


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    kach_vet_visit_state_ids = fields.Many2many(
        "res.country.state", "kach_vet_employee_visit_state_rel", string="Farm visits in",
        domain="[('country_id.code', '=', 'NG')]")


class KachVetAvailability(models.Model):
    _name = "kach_vet.availability"
    _description = "Weekly appointment hours"
    _order = "employee_id, weekday, hour_from"

    employee_id = fields.Many2one("hr.employee", "Professional", required=True, ondelete="cascade",
                                  domain="[('kach_vet_is_vet', '=', True)]",
                                  default=lambda self: self.env.user.employee_id)
    weekday = fields.Selection(WEEKDAYS, "Day", required=True)
    hour_from = fields.Float("From", required=True, default=9.0, help="Nigeria time.")
    hour_to = fields.Float("To", required=True, default=12.0)
    minutes = fields.Integer("Length of each (minutes)", required=True, default=30)
    phone = fields.Boolean("Phone call", default=True)
    video = fields.Boolean("Video call")
    visit = fields.Boolean("Farm visit")
    active = fields.Boolean(default=True)

    @api.constrains("hour_from", "hour_to", "minutes", "phone", "video", "visit")
    def _check_hours(self):
        for rec in self:
            if not 0 <= rec.hour_from < rec.hour_to <= 24 or rec.minutes < 5:
                raise ValidationError(_("Check the hours: they must run forwards, in steps of 5 minutes or more."))
            if not (rec.phone or rec.video or rec.visit):
                raise ValidationError(_("Choose at least one of phone, video or farm visit."))

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._kach_vet_lay_out()
        return records

    def write(self, vals):
        res = super().write(vals)
        self._kach_vet_drop_unbooked()
        self.filtered("active")._kach_vet_lay_out()
        return res

    def unlink(self):
        self._kach_vet_drop_unbooked()
        return super().unlink()

    def _kach_vet_drop_unbooked(self):
        self.env["kach_vet.slot"].sudo().search(
            [("availability_id", "in", self.ids), ("start", ">", fields.Datetime.now()),
             ("appointment_ids", "=", False)]).unlink()

    def _kach_vet_holiday(self, start, end):
        calendar = self.env.ref("kach_vet.calendar_vet_hours", raise_if_not_found=False)
        return bool(calendar) and bool(self.env["resource.calendar.leaves"].sudo().search_count(
            [("resource_id", "=", False), ("calendar_id", "in", (calendar.id, False)),
             ("date_from", "<", end), ("date_to", ">", start)]))

    def _kach_vet_lay_out(self):
        """Create the bookable times for the weeks ahead that do not exist yet."""
        Slot = self.env["kach_vet.slot"].sudo()
        weeks = int(self.env["ir.config_parameter"].sudo().get_param("kach_vet.weeks_ahead") or WEEKS_AHEAD)
        now = fields.Datetime.now()
        today = local(now).date()
        for rec in self.sudo():
            for offset in range(weeks * 7):
                day = today + timedelta(days=offset)
                if str(day.weekday()) != rec.weekday:
                    continue
                minute = int(round(rec.hour_from * 60))
                while minute + rec.minutes <= int(round(rec.hour_to * 60)):
                    begin = TZ.localize(datetime.combine(day, time()) + timedelta(minutes=minute))
                    start = begin.astimezone(pytz.utc).replace(tzinfo=None)
                    end = start + timedelta(minutes=rec.minutes)
                    minute += rec.minutes
                    # a closed time stays in the table, so it is not laid out again
                    if start <= now or rec._kach_vet_holiday(start, end) or Slot.search_count(
                            [("employee_id", "=", rec.employee_id.id), ("start", "<", end), ("end", ">", start)]):
                        continue
                    Slot.create({"employee_id": rec.employee_id.id, "availability_id": rec.id, "start": start, "end": end,
                                 "phone": rec.phone, "video": rec.video, "visit": rec.visit})


class KachVetSlot(models.Model):
    _name = "kach_vet.slot"
    _description = "Bookable time"
    _order = "start, id"

    employee_id = fields.Many2one("hr.employee", "Professional", required=True, ondelete="cascade", index=True,
                                  domain="[('kach_vet_is_vet', '=', True)]",
                                  default=lambda self: self.env.user.employee_id)
    availability_id = fields.Many2one("kach_vet.availability", ondelete="set null", readonly=True)
    start = fields.Datetime(required=True, index=True)
    end = fields.Datetime(required=True)
    phone = fields.Boolean("Phone call", default=True)
    video = fields.Boolean("Video call")
    visit = fields.Boolean("Farm visit")
    closed = fields.Boolean(help="Not offered to customers, for leave or a change of plan.")
    appointment_ids = fields.One2many("kach_vet.appointment", "slot_id")

    @api.depends("employee_id", "start")
    def _compute_display_name(self):
        for rec in self:
            when = local(rec.start).strftime("%a %d %b, %H:%M") if rec.start else ""
            rec.display_name = "%s · %s" % (rec.employee_id.name or "", when)

    @api.constrains("employee_id", "start", "end")
    def _check_overlap(self):
        for rec in self:
            if rec.end <= rec.start:
                raise ValidationError(_("A time must end after it starts."))
            if self.sudo().search_count([("id", "!=", rec.id), ("employee_id", "=", rec.employee_id.id),
                                         ("start", "<", rec.end), ("end", ">", rec.start)]):
                raise ValidationError(_("This professional already has a time then."))


class KachVetAppointment(models.Model):
    _name = "kach_vet.appointment"
    _description = "Appointment"
    _order = "start desc, id desc"

    partner_id = fields.Many2one("res.partner", "Customer", required=True, index=True)
    slot_id = fields.Many2one("kach_vet.slot", "Time", required=True, ondelete="restrict", index=True)
    vet_id = fields.Many2one(related="slot_id.employee_id", string="Professional", store=True, index=True)
    start = fields.Datetime(related="slot_id.start", store=True, index=True)
    end = fields.Datetime(related="slot_id.end", store=True)
    kind = fields.Selection(TYPES, "Type", required=True)
    farm_id = fields.Many2one("kach_vet.farm")
    consultation_id = fields.Many2one("kach_vet.consultation", "Ask a Vet case", ondelete="set null")
    note = fields.Text("What it is about")
    state = fields.Selection([("pending", "Awaiting payment"), ("booked", "Booked"), ("done", "Done"),
                              ("cancelled", "Cancelled")], default="booked", required=True, index=True, copy=False)
    order_id = fields.Many2one("sale.order", "Payment", readonly=True, copy=False)
    paid_on = fields.Datetime(related="order_id.kach_vet_paid_on", string="Paid")
    hold_until = fields.Datetime(readonly=True, copy=False)
    refund_due = fields.Boolean(readonly=True, copy=False)
    reminded_day_on = fields.Datetime(readonly=True, copy=False)
    reminded_hour_on = fields.Datetime(readonly=True, copy=False)

    def init(self):
        # two people cannot take the same time, whatever the code above the database does
        self.env.cr.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS kach_vet_appointment_taken ON kach_vet_appointment (slot_id) "
            "WHERE state IN ('pending', 'booked', 'done')")

    @api.depends("kind", "start", "partner_id")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = "%s · %s · %s" % (rec.partner_id.name or "", rec._kach_vet_kind_label(), rec._kach_vet_when())

    def _kach_vet_kind_label(self):
        return dict(TYPES).get(self.kind, "")

    def _kach_vet_when(self):
        return local(self.start).strftime("%a %d %b %Y, %H:%M") if self.start else ""

    def _kach_vet_tell(self, title, staff=True):
        for rec in self.sudo():
            body = "%s · %s · %s" % (rec._kach_vet_kind_label(), rec._kach_vet_when(), rec.vet_id.name)
            rec.partner_id._kach_vet_notify(title, body, rec, "reminder")
            if staff and rec.vet_id.user_id:
                rec.vet_id.user_id.partner_id._kach_vet_notify(
                    title, "%s · %s" % (rec.partner_id.name, body), rec, "reminder")

    def _kach_vet_confirm(self):
        now = fields.Datetime.now()
        for rec in self.sudo():
            # no "tomorrow" reminder for a time that is already less than a day away
            rec.write({"state": "booked", "hold_until": False,
                       "reminded_day_on": now if rec.start - now < timedelta(hours=24) else False})
            rec._kach_vet_tell(_("Appointment booked"))
            if rec.consultation_id:
                rec.consultation_id._post("system", _("Appointment booked: %(kind)s, %(when)s.",
                                                      kind=rec._kach_vet_kind_label(), when=rec._kach_vet_when()))

    def _kach_vet_paid(self):
        """Money arrived. A hold that had lapsed is restored if the time is still free."""
        for rec in self.sudo():
            if rec.state == "pending":
                rec._kach_vet_confirm()
            elif rec.state == "cancelled":
                taken = self.sudo().search_count([("slot_id", "=", rec.slot_id.id), ("state", "in", TAKEN)])
                if not taken and not rec.slot_id.closed and rec.start > fields.Datetime.now():
                    rec.order_id.message_post(body=_("Paid after the hold lapsed; the time was still free."))
                    if rec.order_id.state == "cancel":
                        rec.order_id.action_draft()
                        rec.order_id.action_confirm()
                        rec.order_id._kach_vet_invoice()
                    rec._kach_vet_confirm()
                else:
                    rec._kach_vet_refund_needed()

    def _kach_vet_refund_needed(self):
        managers = self.env.ref("kach_vet.group_kach_vet_manager").sudo().users
        for rec in self.sudo():
            rec.refund_due = True
            managers.partner_id._kach_vet_notify(_("Refund an appointment fee"), rec.display_name, rec, "system")

    def _kach_vet_cancel(self, title=None):
        for rec in self.sudo().filtered(lambda a: a.state in ("pending", "booked")):
            paid = bool(rec.paid_on)
            was_booked = rec.state == "booked"
            rec.write({"state": "cancelled", "hold_until": False})
            if rec.order_id and not paid:
                rec.order_id.with_context(disable_cancel_warning=True)._action_cancel()
            if paid:
                rec._kach_vet_refund_needed()
            if was_booked:
                rec._kach_vet_tell(title or _("Appointment cancelled"))

    def action_done(self):
        if any(a.state != "booked" for a in self):
            raise UserError(_("Only a booked appointment can be marked done."))
        self.write({"state": "done"})

    def action_cancel(self):
        self.check_access_rule("write")
        self._kach_vet_cancel(_("Appointment cancelled by KPRL"))

    def action_refunded(self):
        self.write({"refund_due": False})

    @api.model
    def _cron_kach_vet_appointments(self):
        now = fields.Datetime.now()
        for rec in self.sudo().search([("state", "=", "pending"), ("hold_until", "<", now)]):
            # ask Paystack before letting go of a time that may have been paid for
            try:
                if rec.order_id.transaction_ids._kach_vet_verify():
                    continue
            except UserError:
                _logger.warning("KachCare: could not check payment for appointment %s", rec.id)
                continue
            rec._kach_vet_cancel()
        for field, hours, title in (("reminded_day_on", 24, _("Appointment tomorrow")),
                                    ("reminded_hour_on", 1, _("Appointment in one hour"))):
            due = self.sudo().search([("state", "=", "booked"), (field, "=", False), ("start", ">", now),
                                      ("start", "<=", now + timedelta(hours=hours))])
            due._kach_vet_tell(title)
            due.write({field: now})
