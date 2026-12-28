"""Voice and video calls between a customer and their professional.

Odoo's own calling carries them: a private Discuss channel, its call sessions, its relay (ICE) servers and
the bus. The channel exists only while the call is open. What stays is this record: who, when and how long.
Nothing is recorded.
"""
import hashlib
import json
import secrets
from datetime import timedelta

import psycopg2

from odoo import _, api, fields, models
from odoo.tools import consteq

from .kach_vet_consultation import OPEN as OPEN_CASES

KINDS = [("voice", "Voice call"), ("video", "Video call")]
LIVE = ("ringing", "active")
RING_SECONDS = 45
LINK_SECONDS = 120
JOIN_EARLY_MINUTES = 10
BUS_TYPE = "kach_vet.call"


class KachVetCallBusy(Exception):
    """One of the two is already on another call."""


class KachVetCall(models.Model):
    _name = "kach_vet.call"
    _description = "Call"
    _order = "started_on desc, id desc"

    partner_id = fields.Many2one("res.partner", "Customer", required=True, index=True, ondelete="cascade")
    employee_id = fields.Many2one("hr.employee", "Professional", required=True, index=True, ondelete="cascade")
    consultation_id = fields.Many2one("kach_vet.consultation", "Ask a Vet case", index=True, ondelete="cascade")
    appointment_id = fields.Many2one("kach_vet.appointment", "Appointment", ondelete="set null")
    kind = fields.Selection(KINDS, "Type", required=True)
    by_customer = fields.Boolean("Called by the customer")
    state = fields.Selection([("ringing", "Ringing"), ("active", "On the call"), ("ended", "Ended"),
                              ("missed", "Missed"), ("declined", "Declined")], default="ringing", required=True, index=True)
    started_on = fields.Datetime("Called", required=True, default=fields.Datetime.now)
    answered_on = fields.Datetime("Answered")
    ended_on = fields.Datetime("Ended")
    seconds = fields.Integer("Length (seconds)")
    length = fields.Char(compute="_compute_length")
    channel_id = fields.Many2one("discuss.channel", ondelete="set null", groups="base.group_system")
    # opening the call in a browser from the phone app: a guest who can reach this call and nothing else
    link_hash = fields.Char(groups="base.group_system")
    link_until = fields.Datetime(groups="base.group_system")
    link_pro = fields.Boolean(groups="base.group_system")
    guest_id = fields.Many2one("mail.guest", "Customer's browser", ondelete="set null", groups="base.group_system")
    pro_guest_id = fields.Many2one("mail.guest", "Professional's browser", ondelete="set null", groups="base.group_system")

    def init(self):
        # nobody is on two calls at once, whatever the code above the database does
        for column in ("partner_id", "employee_id"):
            self.env.cr.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS kach_vet_call_one_%s ON kach_vet_call (%s) "
                "WHERE state IN ('ringing', 'active')" % (column, column))

    @api.depends("seconds")
    def _compute_length(self):
        for rec in self:
            rec.length = rec._kach_vet_length()

    @api.depends("kind", "partner_id")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = "%s · %s" % (dict(KINDS).get(rec.kind, ""), rec.partner_id.name or "")

    def _kach_vet_length(self):
        if not self.seconds:
            return ""
        return _("%s sec") % self.seconds if self.seconds < 60 else _("%s min") % round(self.seconds / 60)

    # ------------------------------------------------------------------ starting
    @api.model
    def _kach_vet_live_for(self, partner, employee):
        domain = [("state", "in", LIVE)]
        if partner and employee:
            domain += ["|", ("partner_id", "=", partner.id), ("employee_id", "=", employee.id)]
        elif partner or employee:
            domain += [("partner_id", "=", partner.id) if partner else ("employee_id", "=", employee.id)]
        else:
            return self.browse()
        found = self.sudo().search(domain)
        found._kach_vet_refresh()
        return found.filtered(lambda c: c.state in LIVE)

    @api.model
    def _kach_vet_start(self, kind, by_customer, partner, employee, case=None, appointment=None):
        """Ring the other person. If the two are already on a call with each other, that call."""
        live = self._kach_vet_live_for(partner, employee)
        same = live.filtered(lambda c: c.partner_id == partner and c.employee_id == employee)
        if same:
            return same
        if live:
            raise KachVetCallBusy()
        try:
            with self.env.cr.savepoint():
                call = self.sudo().create({
                    "kind": kind, "by_customer": by_customer, "partner_id": partner.id, "employee_id": employee.id,
                    "consultation_id": case.id if case else False, "appointment_id": appointment.id if appointment else False})
        except psycopg2.errors.UniqueViolation:  # both pressed Call together
            raise KachVetCallBusy()
        # a plain channel: Odoo rings and posts by itself only in chats, and this call does both its own way
        call.channel_id = self.env["discuss.channel"].sudo().create({
            "name": _("KachCare call"), "channel_type": "channel", "group_public_id": False,
            "channel_member_ids": [(0, 0, {"partner_id": p.id, "is_pinned": False})
                                   for p in partner | employee.user_id.partner_id]})
        call._kach_vet_tell()
        return call

    # ------------------------------------------------------------------ the two sides
    def _kach_vet_name(self, pro):
        return (self.employee_id if pro else self.partner_id).name

    def _kach_vet_side_domain(self, pro):
        partner = self.employee_id.user_id.partner_id if pro else self.partner_id
        return partner, (self.pro_guest_id if pro else self.guest_id)

    def _kach_vet_session(self, pro):
        """The open call session of one side, on whichever of their devices it is."""
        partner, guest = self._kach_vet_side_domain(pro)
        return self.channel_id.rtc_session_ids.filtered(
            lambda s: (s.partner_id and s.partner_id == partner) or (s.guest_id and s.guest_id == guest))[:1]

    def _kach_vet_payload(self, pro):
        """What one side is told."""
        self.ensure_one()
        other = not pro
        return {
            "id": self.id, "kind": self.kind, "kind_label": dict(KINDS)[self.kind], "state": self.state, "pro": pro,
            "mine": self.by_customer != pro, "name": self._kach_vet_name(other),
            "title": self.employee_id.job_title or None if other else None,
            "case_id": self.consultation_id.id or None, "appointment_id": self.appointment_id.id or None,
            "ring_until": self.started_on + timedelta(seconds=RING_SECONDS), "answered_on": self.answered_on or None,
            "seconds": self.seconds, "peer": self._kach_vet_session(other).id or None,
        }

    def _kach_vet_tell(self):
        """Both sides hear about every change at once, on every device where the app is open."""
        for rec in self.sudo():
            for pro in (True, False):
                payload = json.loads(json.dumps(rec._kach_vet_payload(pro), default=lambda v: v.isoformat() + "Z"))
                partner, guest = rec._kach_vet_side_domain(pro)
                self.env["bus.bus"].sudo()._sendmany([(t, BUS_TYPE, payload) for t in (partner, guest) if t])

    # ------------------------------------------------------------------ on the call
    def _kach_vet_join(self, pro, guest=None):
        """Odoo's call session for one side. The other side joining a ringing call answers it."""
        self.ensure_one()
        partner, _guest = self._kach_vet_side_domain(pro)
        self._kach_vet_session(pro).unlink()  # one device per person
        members = self.channel_id.channel_member_ids
        member = members.filtered(lambda m: m.guest_id == guest if guest else m.partner_id == partner)[:1]
        if not member:
            member = self.env["discuss.channel.member"].sudo().create(dict(
                {"channel_id": self.channel_id.id, "is_pinned": False},
                **({"guest_id": guest.id} if guest else {"partner_id": partner.id})))
        joined = member.sudo()._rtc_join_call()
        self.invalidate_recordset()
        if self.state == "ringing" and pro == self.by_customer:
            self.write({"state": "active", "answered_on": fields.Datetime.now()})
        self._kach_vet_tell()
        return {"session_id": joined["sessionId"], "ice_servers": joined["iceServers"] or [],
                "call": self._kach_vet_payload(pro)}

    def _kach_vet_end(self, state=None, when=None):
        """Close it. An unanswered call was missed, or declined by the person it rang for."""
        for rec in self.sudo().filtered(lambda c: c.state in LIVE):
            when = when or fields.Datetime.now()
            answered = rec.state == "active"
            rec.write({"state": "ended" if answered else state or "missed", "ended_on": when, "link_hash": False,
                       "seconds": max(1, int((when - rec.answered_on).total_seconds())) if answered else 0})
            rec._kach_vet_tell()
            channel, guests = rec.channel_id, rec.guest_id | rec.pro_guest_id
            channel.rtc_session_ids.unlink()
            channel.unlink()
            guests.unlink()
            label = dict(KINDS)[rec.kind]
            if answered:
                text = "%s · %s" % (label, rec._kach_vet_length())
            else:
                text = _("Missed %s") % label.lower() if rec.state == "missed" else _("%s not answered") % label
            if rec.consultation_id:
                rec.consultation_id._post("system", text)
            if rec.state == "missed":
                called = rec.employee_id.user_id.partner_id if rec.by_customer else rec.partner_id
                called._kach_vet_notify(
                    _("Missed %(kind)s from %(name)s", kind=label.lower(), name=rec._kach_vet_name(not rec.by_customer)),
                    rec.consultation_id.subject or "", rec.consultation_id or rec.appointment_id, "case")

    def _kach_vet_refresh(self):
        """Close what nobody ended: rang too long, or both sides are gone."""
        now = fields.Datetime.now()
        for rec in self.sudo().filtered(lambda c: c.state in LIVE):
            if rec.state == "ringing":
                if rec.started_on + timedelta(seconds=RING_SECONDS) < now:
                    rec._kach_vet_end("missed")
                continue
            sessions = rec.channel_id.rtc_session_ids
            last = max(sessions.mapped("write_date"), default=now)
            sessions._delete_inactive_rtc_sessions()
            rec.channel_id.invalidate_recordset()
            if not rec.channel_id.rtc_session_ids:
                rec._kach_vet_end(when=last)

    @api.model
    def _cron_kach_vet_calls(self):
        self.sudo().search([("state", "in", LIVE)])._kach_vet_refresh()

    # ------------------------------------------------------------------ opening it from the phone app
    def _kach_vet_make_link(self, pro):
        token = secrets.token_urlsafe(32)
        self.sudo().write({"link_hash": hashlib.sha256(token.encode()).hexdigest(), "link_pro": pro,
                           "link_until": fields.Datetime.now() + timedelta(seconds=LINK_SECONDS)})
        return token

    def _kach_vet_use_link(self, token):
        """The guest the link stands for, once. None when it is wrong, used, late or the call is over."""
        self.ensure_one()
        rec = self.sudo()
        # locked, so two requests with one link cannot both use it
        self.env.cr.execute("SELECT 1 FROM kach_vet_call WHERE id = %s FOR UPDATE", [rec.id])
        rec.invalidate_recordset()
        if rec.state not in LIVE or not rec.link_hash or rec.link_until < fields.Datetime.now() \
                or not consteq(rec.link_hash, hashlib.sha256(token.encode()).hexdigest()):
            return None
        pro = rec.link_pro
        guest = self.env["mail.guest"].sudo().create({"name": rec._kach_vet_name(pro)})
        old = rec.pro_guest_id if pro else rec.guest_id
        rec.write({"link_hash": False, "pro_guest_id" if pro else "guest_id": guest.id})
        old.unlink()
        return guest


class KachVetConsultation(models.Model):
    _inherit = "kach_vet.consultation"

    calls_enabled = fields.Boolean("Calls allowed", copy=False,
                                   help="The professional has turned on voice and video calls for this case.")
    call_ids = fields.One2many("kach_vet.call", "consultation_id", "Calls", readonly=True)

    def write(self, vals):
        if "vet_id" in vals and "calls_enabled" not in vals:  # the next professional decides for themselves
            moved = self.filtered(lambda c: c.calls_enabled and c.vet_id.id != vals["vet_id"])
            if moved:
                super(KachVetConsultation, moved).write({"calls_enabled": False})
        return super().write(vals)

    def _kach_vet_can_call(self):
        self.ensure_one()
        return bool(self.calls_enabled and self.state in OPEN_CASES and self.vet_id.user_id)

    def _kach_vet_allow_calls(self, enabled):
        self.ensure_one()
        if self.calls_enabled != enabled:
            self.calls_enabled = enabled
            self._post("system", _("Voice and video calls are on for this request.") if enabled
                       else _("Voice and video calls are off for this request."))


class KachVetAppointment(models.Model):
    _inherit = "kach_vet.appointment"

    call_ids = fields.One2many("kach_vet.call", "appointment_id", "Calls", readonly=True)

    def _kach_vet_can_join(self):
        """A booked video call opens a little early and stays open until its time is over."""
        self.ensure_one()
        now = fields.Datetime.now()
        return bool(self.kind == "video" and self.state == "booked" and self.vet_id.user_id
                    and self.start - timedelta(minutes=JOIN_EARLY_MINUTES) <= now <= self.end)
