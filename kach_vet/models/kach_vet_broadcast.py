"""Broadcasts (plan "Odoo backend"): a message to a chosen audience of customers who agreed to news,
approved by a manager before it goes."""
import math

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from .kach_vet_reminder import TZ
from .kach_vet_unit import PURPOSES
from .res_partner import CUSTOMER_TYPES

SMS_LENGTH = 160
LOCKED = {"name", "message", "send_push", "send_sms", "account_type", "species_ids", "state_ids", "unit_purpose", "scheduled_at"}


class KachVetBroadcast(models.Model):
    _name = "kach_vet.broadcast"
    _description = "Broadcast to customers"
    _order = "id desc"

    name = fields.Char("Title", required=True, size=80)
    message = fields.Text(required=True)
    send_push = fields.Boolean("Pop up in the app", default=True)
    send_sms = fields.Boolean("Also by SMS", help="Only to customers who switched on product news by SMS.")
    account_type = fields.Selection(CUSTOMER_TYPES, "Account type")
    species_ids = fields.Many2many("kach_vet.species", "kach_vet_broadcast_species_rel", string="Keeps any of")
    state_ids = fields.Many2many("res.country.state", "kach_vet_broadcast_state_rel", string="In",
                                 domain=[("country_id.code", "=", "NG")])
    unit_purpose = fields.Selection(PURPOSES, "Has an active flock or herd of")
    scheduled_at = fields.Datetime("Send at", help="Empty: as soon as a manager approves it.")
    state = fields.Selection([("draft", "Draft"), ("review", "Waiting for approval"), ("approved", "Approved"),
                              ("sent", "Sent"), ("cancelled", "Cancelled")], default="draft", required=True, copy=False)
    approved_by_id = fields.Many2one("res.users", "Approved by", readonly=True, copy=False)
    sent_on = fields.Datetime(readonly=True, copy=False)
    sent_count = fields.Integer("Sent to", readonly=True, copy=False)
    reach = fields.Integer("Estimated reach", compute="_compute_estimate")
    sms_reach = fields.Integer("Would get an SMS", compute="_compute_estimate")
    sms_parts = fields.Integer("Text messages", compute="_compute_estimate")
    sms_cost = fields.Float("Estimated SMS cost", compute="_compute_estimate")

    def _kach_vet_audience(self):
        """Only customers with an app account who agreed to news and offers."""
        self.ensure_one()
        domain = [("kach_vet_type", "!=", False), ("kach_vet_contact_ok", "=", True), ("user_ids.share", "=", True)]
        if self.account_type:
            domain.append(("kach_vet_type", "=", self.account_type))
        species = self.species_ids.ids
        if species:
            domain += ["|", "|", ("kach_vet_species_ids", "in", species), ("kach_vet_animal_ids.species_id", "in", species),
                       ("kach_vet_farm_ids.unit_ids.species_id", "in", species)]
        if self.state_ids:
            domain += ["|", ("state_id", "in", self.state_ids.ids), ("kach_vet_farm_ids.state_id", "in", self.state_ids.ids)]
        if self.unit_purpose:
            units = self.env["kach_vet.unit"].sudo().search(
                [("purpose", "=", self.unit_purpose), ("status", "=", "active")])
            domain.append(("id", "in", units.farm_id.partner_id.ids))
        # sudo: the audience must not depend on who is looking
        return self.env["res.partner"].sudo().search(domain)

    def _kach_vet_sms_text(self):
        return "%s: %s" % (self.name, self.message)

    @api.depends("name", "message", "send_sms", "account_type", "species_ids", "state_ids", "unit_purpose")
    def _compute_estimate(self):
        price = float(self.env["ir.config_parameter"].sudo().get_param("kach_vet.sms_unit_cost", 0) or 0)
        for rec in self:
            partners = rec._kach_vet_audience()
            texted = partners.filtered(
                lambda p: rec.send_sms and p._kach_vet_preference().product_sms and (p.kach_vet_phone or p.phone))
            rec.reach = len(partners)
            rec.sms_reach = len(texted)
            length = len("%s – KachCare" % rec._kach_vet_sms_text())
            rec.sms_parts = len(texted) * math.ceil(length / SMS_LENGTH)
            rec.sms_cost = rec.sms_parts * price

    def write(self, vals):
        if LOCKED & set(vals) and any(rec.state != "draft" for rec in self):
            raise UserError(_("Reset the broadcast to draft before changing it."))
        # the workflow fields move only through the buttons below
        if {"state", "approved_by_id"} & set(vals) and not self.env.su:
            raise UserError(_("Use the buttons to move a broadcast on."))
        return super().write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals.pop("state", None)
            vals.pop("approved_by_id", None)
        return super().create(vals_list)

    def _move(self, allowed, vals):
        self.check_access_rights("write")
        if any(rec.state not in allowed for rec in self):
            raise UserError(_("That step isn't possible from here."))
        self.sudo().write(vals)  # sudo: access checked above, the workflow fields are locked to users

    def action_submit(self):
        self._move(("draft",), {"state": "review"})

    def action_approve(self):
        if not self.env.user.has_group("kach_vet.group_kach_vet_manager"):
            raise AccessError(_("Only a KachCare manager can approve a broadcast."))
        self._move(("review",), {"state": "approved", "approved_by_id": self.env.uid})
        for rec in self:
            self.env.ref("kach_vet.cron_broadcasts").sudo()._trigger(rec.scheduled_at or None)

    def action_draft(self):
        self._move(("review", "approved", "cancelled"), {"state": "draft", "approved_by_id": False})

    def action_cancel(self):
        self._move(("draft", "review", "approved"), {"state": "cancelled"})

    @api.model
    def _cron_kach_vet_broadcasts(self):
        now = fields.Datetime.now()
        hour = fields.Datetime.context_timestamp(self.with_context(tz=TZ.zone), now).hour
        for rec in self.sudo().search([("state", "=", "approved"), "|", ("scheduled_at", "=", False),
                                       ("scheduled_at", "<=", now)]):
            # texts are not sent at night; a broadcast with SMS waits for the morning
            if rec.send_sms and not 6 <= hour < 21:
                continue
            partners = rec._kach_vet_audience()
            partners._kach_vet_notify(rec.name, rec.message, None, "product", popup=rec.send_push,
                                      sms_text=rec._kach_vet_sms_text() if rec.send_sms else None)
            rec.write({"state": "sent", "sent_on": now, "sent_count": len(partners)})
