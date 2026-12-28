"""KachCare alerts are ordinary Odoo messages: one mail.message plus a mail.notification per recipient.

Odoo's inbox *setting* is for internal users only, but its notification rows (with read state) and
bus channels work for any partner, so customers and staff share one mechanism.
"""
from datetime import timedelta

from markupsafe import Markup

from odoo import api, fields, models
from odoo.tools import html2plaintext

KINDS = [("reminder", "Reminder"), ("case", "Consultation"), ("content", "New technical content"), ("system", "Account"), ("product", "Product news")]
BUS_TYPE = "kach_vet.notification"
KEEP_DAYS = 180


class ResPartner(models.Model):
    _inherit = "res.partner"

    kach_vet_sms_month = fields.Char(copy=False, groups="base.group_system")
    kach_vet_sms_used = fields.Integer(copy=False, groups="base.group_system")

    def _kach_vet_notify(self, title, body="", record=None, kind="system", popup=True, sms_text=None):
        """One alert to these partners, shown in their bell and pushed live over the bus."""
        partners = self.sudo().filtered("active")
        if not partners:
            return self.env["mail.message"]
        message = self.env["mail.message"].sudo().create({
            "message_type": "user_notification",
            "subtype_id": self.env["ir.model.data"]._xmlid_to_res_id("mail.mt_note"),
            "author_id": self.env.ref("base.partner_root").id,
            "email_from": False,
            "reply_to": False,  # nothing to reply to, and records without a chatter cannot supply one
            "model": record._name if record else False,
            "res_id": record.id if record else False,
            "subject": title,
            "body": Markup("<p>%s</p>") % (body or ""),
            "kach_vet_kind": kind,
            "partner_ids": [(6, 0, partners.ids)],
            "notification_ids": [(0, 0, {"res_partner_id": p.id, "notification_type": "inbox",
                                         "notification_status": "sent"}) for p in partners],
        })
        for partner in partners:
            toast = partner._kach_vet_deliver(title, body, kind, sms_text) and popup
            self.env["bus.bus"].sudo()._sendone(partner, BUS_TYPE, {"title": title, "kind": kind, "toast": toast})
        return message

    def _kach_vet_deliver(self, title, body, kind, sms_text=None):
        """The channels the customer chose, besides the bell. True if the app may pop it up now."""
        self.ensure_one()
        if kind not in ("reminder", "case", "content", "product") or self.user_ids.filtered(lambda u: not u.share):
            return False
        prefs = self._kach_vet_preference()
        quiet = self._kach_vet_quiet_now() and not (kind == "case" and prefs.case_bypass)
        # reminders send their own text message (each one has its own switch)
        # a broadcast says itself whether it goes by SMS
        text = sms_text if kind == "product" else title
        if kind != "reminder" and text and prefs["%s_sms" % kind] and not quiet:
            self._kach_vet_sms(text)
        if prefs["%s_email" % kind] and self.kach_vet_email_verified:
            self.env["mail.mail"].sudo().create({
                "subject": title, "email_to": self.email_formatted,
                "body_html": Markup("<p>%s</p><p>%s</p>") % (title, body or ""), "auto_delete": True})
        return bool(prefs["%s_push" % kind]) and not quiet

    def _kach_vet_sms(self, text):
        """Send one SMS within the monthly allowance. True if Odoo accepted it."""
        self.ensure_one()
        partner = self.sudo()
        number = partner.kach_vet_phone or partner.mobile or partner.phone
        month = fields.Date.context_today(self).strftime("%Y-%m")
        used = partner.kach_vet_sms_used if partner.kach_vet_sms_month == month else 0
        quota = int(self.env["ir.config_parameter"].sudo().get_param("kach_vet.sms_monthly_quota", 10))
        if not number or used >= quota:
            return False
        sms = self.env["sms.sms"].sudo().create({"number": number, "body": "%s – KachCare" % text})
        sms.send(raise_exception=False)
        if sms.exists() and sms.state == "error":
            return False
        partner.write({"kach_vet_sms_month": month, "kach_vet_sms_used": used + 1})
        return True


class MailMessage(models.Model):
    _inherit = "mail.message"

    kach_vet_kind = fields.Selection(KINDS, "KachCare alert", index=True, readonly=True)

    def _kach_vet_link(self, partner=None):
        """Where the web app should go for this alert."""
        self.ensure_one()
        paths = {"kach_vet.reminder": "/reminders/%s", "kach_vet.unit": "/units/%s", "kach_vet.farm": "/farms/%s",
                 "kach_vet.consultation": "/vet/cases/%s", "sale.order": "/orders/%s",
                 "kach_vet.appointment": "/appointments/%s", "kach_vet.article": "/learn/a/%s"}
        if partner and self.model in ("kach_vet.consultation", "kach_vet.appointment") and self.res_id \
                and partner.sudo().user_ids.filtered(lambda u: not u.share):  # staff open the dashboard, not the customer's screen
            record = self.env[self.model].sudo().browse(self.res_id).exists()
            if record and record.partner_id != partner:
                return "/pro/cases/%s" % self.res_id if self.model == "kach_vet.consultation" else "/pro?queue=appointments"
        if partner and self.model == "sale.order" and self.res_id:
            order = self.env["sale.order"].sudo().browse(self.res_id).exists()
            if order.partner_id != partner:
                distributor = partner._kach_vet_distributor()
                theirs = order.kach_vet_distributor_id == distributor or (
                    order.kach_vet_route == "offered" and distributor in order._kach_vet_open_offers().partner_id)
                return "/distributor/orders/%s" % order.id if distributor and theirs and order.state == "sale" else None
        path = paths.get(self.model)
        return (path % self.res_id if "%s" in path else path) if path and self.res_id else None

    def _kach_vet_data(self, notification):
        return {"id": notification.id, "title": self.subject or "", "kind": self.kach_vet_kind,
                "body": html2plaintext(self.body or "").strip(), "date": self.date, "read": notification.is_read,
                "link": self._kach_vet_link(notification.res_partner_id), "res_model": self.model or None, "res_id": self.res_id or None}

    @api.autovacuum
    def _gc_kach_vet_alerts(self):
        limit = fields.Datetime.now() - timedelta(days=KEEP_DAYS)
        self.sudo().search([("kach_vet_kind", "!=", False), ("date", "<", limit)]).unlink()


class ResUsers(models.Model):
    _inherit = "res.users"

    @api.model
    def _kach_vet_alerts(self, unread_only=False):
        domain = [("res_partner_id", "=", self.env.user.partner_id.id), ("mail_message_id.kach_vet_kind", "!=", False)]
        if unread_only:
            domain.append(("is_read", "=", False))
        return self.env["mail.notification"].sudo(), domain  # sudo: always limited to the current user's own rows

    @api.model
    def kach_vet_bell(self, limit=15):
        """The back office bell: unread count and the latest alerts."""
        Notification, domain = self._kach_vet_alerts()
        rows = Notification.search(domain, order="id desc", limit=min(int(limit), 50))
        return {"show": self.env.user.has_group("kach_vet.group_kach_vet_user"),
                "count": Notification.search_count(self._kach_vet_alerts(unread_only=True)[1]),
                "items": [n.mail_message_id._kach_vet_data(n) for n in rows]}

    @api.model
    def kach_vet_bell_read(self, ids=None):
        """Mark the listed alerts read, or all of them."""
        Notification, domain = self._kach_vet_alerts(unread_only=True)
        if ids is not None:
            domain.append(("id", "in", [int(i) for i in ids]))
        Notification.search(domain).write({"is_read": True})
        return True
