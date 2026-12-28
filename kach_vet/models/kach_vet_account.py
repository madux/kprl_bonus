"""Account and privacy (plan S25 and "Privacy and NDPA compliance"): notification choices, consent,
data export and account deletion."""
import base64
import json
import logging
import secrets
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.http import request
from odoo.exceptions import UserError

from .kach_vet_consultation import OPEN as OPEN_CASES
from .kach_vet_reminder import OPEN as OPEN_REMINDERS, TZ, _is_quiet

_logger = logging.getLogger(__name__)

TOPICS = ("reminder", "case", "content", "product")
CHANNELS = ("push", "sms", "email")
# SMS for care reminders was already on before preferences existed; paid channels are otherwise opt-in
ON_BY_DEFAULT = {"reminder_push", "reminder_sms", "case_push", "content_push", "product_push"}
GRACE_DAYS = 30
EXPORT_HOURS = 48
EXPORT_KEEP_DAYS = 7


class KachVetPreference(models.Model):
    _name = "kach_vet.preference"
    _description = "Notification preferences"

    partner_id = fields.Many2one("res.partner", required=True, index=True, ondelete="cascade")
    reminder_push = fields.Boolean(default=True)
    reminder_sms = fields.Boolean(default=True)
    reminder_email = fields.Boolean()
    case_push = fields.Boolean(default=True)
    case_sms = fields.Boolean()
    case_email = fields.Boolean()
    content_push = fields.Boolean(default=True)
    content_sms = fields.Boolean()
    content_email = fields.Boolean()
    product_push = fields.Boolean(default=True)
    product_sms = fields.Boolean()
    product_email = fields.Boolean()
    quiet_on = fields.Boolean(default=True)
    quiet_start = fields.Float(default=21.0)
    quiet_end = fields.Float(default=6.0)
    case_bypass = fields.Boolean("Case replies can come through quiet hours", default=True)

    _sql_constraints = [("partner_uniq", "unique(partner_id)", "One set of preferences per customer.")]

    def write(self, vals):
        result = super().write(vals)
        if {"quiet_on", "quiet_start", "quiet_end"} & set(vals):
            Reminder = self.env["kach_vet.reminder"].sudo()
            waiting = Reminder.search([("partner_id", "in", self.partner_id.ids), ("state", "in", OPEN_REMINDERS)])
            self.env.add_to_compute(Reminder._fields["next_notify_at"], waiting)
        return result


class ResPartner(models.Model):
    _inherit = "res.partner"

    kach_vet_lga = fields.Char("LGA", size=80)

    def _kach_vet_preference(self, create=False):
        """This customer's preferences; unsaved defaults when they never changed them."""
        self.ensure_one()
        Preference = self.env["kach_vet.preference"].sudo()
        found = Preference.search([("partner_id", "=", self.id)], limit=1)
        if found:
            return found
        if create:
            return Preference.create({"partner_id": self.id})
        return Preference.new({"partner_id": self.id, "quiet_on": True, "quiet_start": 21.0, "quiet_end": 6.0,
                               "case_bypass": True, "missing_record": True, "season_advice": True,
                               **{"%s_%s" % (t, c): "%s_%s" % (t, c) in ON_BY_DEFAULT for t in TOPICS for c in CHANNELS}})

    def _kach_vet_quiet_now(self):
        prefs = self._kach_vet_preference()
        local = fields.Datetime.context_timestamp(self.with_context(tz=TZ.zone), fields.Datetime.now())
        return _is_quiet(prefs, local.hour + local.minute / 60)

    def _kach_vet_consented(self, kind):
        """The latest answer counts: consent rows are never changed, only added."""
        self.ensure_one()
        row = self.env["kach_vet.consent"].sudo().search(
            [("partner_id", "=", self.id), ("consent_type", "=", kind)], limit=1)
        return bool(row.granted)

    def _kach_vet_record_consent(self, kind, granted, ip=None, channel="web"):
        self.ensure_one()
        version = self.env["ir.config_parameter"].sudo().get_param("kach_vet.policy_version", "1.0")
        self.env["kach_vet.consent"].sudo().create({
            "partner_id": self.id, "consent_type": kind, "granted": granted, "policy_version": version,
            "ip": ip, "channel": channel})

    def _kach_vet_needs_consent(self):
        """True until the current Terms and Privacy Policy have been accepted."""
        self.ensure_one()
        version = self.env["ir.config_parameter"].sudo().get_param("kach_vet.policy_version", "1.0")
        Consent = self.env["kach_vet.consent"].sudo()
        return not all(Consent.search_count(
            [("partner_id", "=", self.id), ("consent_type", "=", kind), ("granted", "=", True),
             ("policy_version", "=", version)]) for kind in ("terms", "privacy"))


class KachVetDataRequest(models.Model):
    _name = "kach_vet.data.request"
    _description = "Data export or account deletion request"
    _order = "id desc"
    _rec_name = "partner_id"

    partner_id = fields.Many2one("res.partner", "Customer", required=True, index=True, ondelete="cascade")
    kind = fields.Selection([("export", "Data export"), ("delete", "Account deletion")], required=True)
    state = fields.Selection([("pending", "Pending"), ("done", "Done"), ("cancelled", "Cancelled"),
                              ("blocked", "Blocked"), ("failed", "Failed")], default="pending", required=True, index=True)
    due_at = fields.Datetime("Act by", compute="_compute_due_at", store=True, readonly=False)
    done_on = fields.Datetime(readonly=True, copy=False)
    note = fields.Char(readonly=True)
    attachment_ids = fields.Many2many("ir.attachment", "kach_vet_data_request_file_rel", string="Files", copy=False)

    @api.depends("kind")
    def _compute_due_at(self):
        for rec in self:
            delay = timedelta(days=GRACE_DAYS) if rec.kind == "delete" else timedelta(hours=EXPORT_HOURS)
            rec.due_at = (rec.create_date or fields.Datetime.now()) + delay

    @api.constrains("partner_id", "kind")
    def _check_customer(self):
        for rec in self:
            if rec.kind == "delete" and any(not user.share for user in rec.partner_id.with_context(active_test=False).user_ids):
                raise UserError(_("Staff accounts are not deleted this way."))

    # ------------------------------------------------------------------ deletion
    @api.model
    def _kach_vet_blockers(self, partner):
        """What has to be settled before the account can go."""
        cases = self.env["kach_vet.consultation"].sudo().search(
            [("partner_id", "=", partner.id), ("state", "in", OPEN_CASES)])
        farms = self.env["kach_vet.farm"].sudo().search([("partner_id", "=", partner.id)]).filtered(
            lambda f: f.member_ids.filtered(lambda m: m.state == "active" and m.partner_id != partner))
        return cases, farms

    @api.model
    def _kach_vet_cancel_deletion(self, partner):
        """Signing in during the grace period keeps the account."""
        waiting = self.sudo().search([("partner_id", "=", partner.id), ("kind", "=", "delete"),
                                      ("state", "=", "pending")])
        waiting.write({"state": "cancelled", "note": "Signed in again"})
        return bool(waiting)

    @api.model
    def _cron_kach_vet_data_requests(self):
        for rec in self.sudo().search([("state", "=", "pending"), ("kind", "=", "export")]):
            rec._kach_vet_run(rec._kach_vet_export)
        for rec in self.sudo().search([("state", "=", "pending"), ("kind", "=", "delete"),
                                       ("due_at", "<=", fields.Datetime.now())]):
            rec._kach_vet_run(rec._kach_vet_delete)

    def _kach_vet_run(self, job):
        try:
            with self.env.cr.savepoint():
                job()
        except Exception:
            _logger.exception("KachCare data request %s failed", self.id)
            self.write({"state": "failed", "note": "See the server log"})

    def action_run(self):
        """Back office: handle a request now (also for requests received by email)."""
        self.check_access_rights("write")
        for rec in self.filtered(lambda r: r.state in ("pending", "failed", "blocked")).sudo():
            rec.state = "pending"
            rec._kach_vet_run(rec._kach_vet_export if rec.kind == "export" else rec._kach_vet_delete)

    def action_cancel(self):
        self.filtered(lambda r: r.state != "done").write({"state": "cancelled"})

    # ------------------------------------------------------------------ export
    def _kach_vet_export_data(self):
        """Everything held about the customer, as plain values."""
        partner = self.partner_id.sudo()
        env = self.sudo().env

        def read(model, domain, names):
            records = env[model].with_context(active_test=False).search(domain)
            return [{name: _plain(record, name) for name in names} for record in records]

        mine = [("partner_id", "=", partner.id)]
        cases = env["kach_vet.consultation"].search(mine)
        return {
            "profile": {name: _plain(partner, name) for name in (
                "name", "email", "kach_vet_phone", "kach_vet_lga", "state_id", "city", "street", "kach_vet_type",
                "kach_vet_keeps_pets", "kach_vet_has_farm", "create_date")},
            "consents": read("kach_vet.consent", mine, ["consent_type", "granted", "policy_version", "create_date"]),
            "animals": read("kach_vet.animal", mine, ["name", "species_id", "sex", "birth_date", "status", "owner_notes"]),
            "farms": read("kach_vet.farm", mine, ["name", "farm_type", "city", "lga", "state_id"]),
            "flocks_and_herds": read("kach_vet.unit", mine, ["name", "farm_id", "species_id", "start_date", "status"]),
            "daily_records": read("kach_vet.farm.record", [("unit_id.partner_id", "=", partner.id)],
                                  ["unit_id", "date", "mortality", "culls", "sold", "added", "feed_kg",
                                   "water_litres", "eggs_collected", "avg_weight_g", "notes"]),
            "health_records": read("kach_vet.health.record", mine, [
                "record_type", "date", "summary", "animal_id", "unit_id", "farm_id", "dose", "notes"]),
            "reminders": read("kach_vet.reminder", mine, ["name", "reminder_type", "due_date", "state", "note"]),
            "consultations": [{
                **{name: _plain(case, name) for name in
                   ("name", "create_date", "state", "subject", "description", "outcome_summary", "rating")},
                "messages": [{"date": _plain(m, "create_date"), "from": m.employee_id.name or m.author_kind, "text": m.body}
                             for m in case.message_ids.filtered(lambda m: not m.hidden and not m.is_internal)],
            } for case in cases],
            "orders": [{**{name: _plain(o, name) for name in ("name", "kach_vet_placed_on", "state", "amount_total")},
                        "items": [{"product": line.name, "quantity": line.product_uom_qty} for line in o.order_line]}
                       for o in env["sale.order"].search(mine + [("kach_vet_placed_on", "!=", False)])],
            "appointments": read("kach_vet.appointment", mine, ["start", "kind", "state", "note"]),
            "calls": read("kach_vet.call", mine, ["started_on", "kind", "employee_id", "state", "seconds"]),
            "assistant_chats": [{"date": _plain(c, "last_on"), "messages": [
                {"date": _plain(m, "create_date"), "from": m.author, "text": m.body} for m in c.message_ids]}
                for c in env["kach_vet.ai.chat"].search(mine)],
            "saved": [s.product_id.name or s.article_id.name for s in env["kach_vet.saved"].search(mine)],
            "devices": read("kach_vet.device", [("user_id", "in", partner.user_ids.ids)],
                            ["name", "platform", "create_date", "last_seen", "revoked"]),
        }

    def _kach_vet_export(self):
        self.ensure_one()
        data = self._kach_vet_export_data()
        files = [("kachcare-my-data.json", "application/json",
                  json.dumps(data, indent=2, default=str, ensure_ascii=False).encode())]
        try:
            pdf = self.env["ir.actions.report"].sudo()._render_qweb_pdf(
                "kach_vet.action_report_export", res_ids=self.ids)[0]
            files.append(("kachcare-summary.pdf", "application/pdf", pdf))
        except Exception:
            _logger.warning("KachCare export %s: the PDF summary could not be made", self.id, exc_info=True)
            self.note = "PDF summary could not be made; the JSON file is complete."
        self.attachment_ids = [(0, 0, {"name": name, "mimetype": mimetype, "datas": base64.b64encode(content),
                                       "res_model": self._name, "res_id": self.id})
                               for name, mimetype, content in files]
        self.write({"state": "done", "done_on": fields.Datetime.now()})
        partner = self.partner_id
        partner._kach_vet_notify(_("Your data is ready"),
                                 _("Download it from Account within %s days.") % EXPORT_KEEP_DAYS, None, "system")
        # personal data only goes to an address that was confirmed to be theirs
        if partner.kach_vet_email_verified:
            self.env["mail.mail"].sudo().create({
                "subject": _("Your KachCare data"), "email_to": partner.email_formatted,
                "body_html": "<p>%s</p>" % _("The data you asked for is attached."),
                "attachment_ids": [(6, 0, [a.copy({"res_model": "mail.mail", "res_id": 0}).id
                                           for a in self.attachment_ids])],
                "auto_delete": True})

    # ------------------------------------------------------------------ anonymise
    def _kach_vet_delete(self):
        """Delete the customer's animals, farms, photos and messages and anonymise who they were.

        Consent history and the audit log stay (proof of what was agreed and done); usage events
        stay without a name.
        """
        self.ensure_one()
        partner = self.partner_id.sudo()
        cases, farms = self._kach_vet_blockers(partner)
        if cases or farms:
            self.write({"state": "blocked", "note": "Open cases or a farm with other members: %s" % ", ".join(
                cases.mapped("name") + farms.mapped("name"))})
            partner._kach_vet_notify(_("Your account was not deleted"),
                                     _("A case is open or a farm still has other members."), None, "system")
            return
        env = self.sudo().with_context(active_test=False).env
        mine = [("partner_id", "=", partner.id)]
        users = env["res.users"].search([("partner_id", "=", partner.id)])
        phone = partner.kach_vet_phone

        cases = env["kach_vet.consultation"].search(mine)
        animals = env["kach_vet.animal"].search(mine)
        farms = env["kach_vet.farm"].search(mine)
        records = env["kach_vet.health.record"].search(
            ["|", "|", ("partner_id", "=", partner.id), ("animal_id", "in", animals.ids), ("farm_id", "in", farms.ids)])
        files = cases.message_ids.attachment_ids | cases.attachment_ids | animals.attachment_ids | farms.attachment_ids | records.attachment_ids
        for model, rows in (("kach_vet.consultation", cases), ("kach_vet.animal", animals), ("kach_vet.farm", farms),
                            ("kach_vet.health.record", records), ("res.partner", partner),
                            (self._name, self.search(mine))):
            files |= env["ir.attachment"].search([("res_model", "=", model), ("res_id", "in", rows.ids),
                                                  "|", ("res_field", "=", False), ("res_field", "!=", False)])
        env["mail.message"].search([("kach_vet_kind", "!=", False), ("partner_ids", "in", partner.ids),
                                    ("model", "in", ["kach_vet.reminder", "kach_vet.unit", "kach_vet.consultation"])]
                                   ).filtered(lambda m: m.partner_ids == partner).unlink()
        env["mail.notification"].search([("res_partner_id", "=", partner.id),
                                         ("mail_message_id.kach_vet_kind", "!=", False)]).unlink()
        env["kach_vet.reminder"].search(mine).unlink()
        cases.unlink()
        records.unlink()
        animals.unlink()
        farms.unlink()
        files.exists().unlink()
        env["kach_vet.saved"].search(mine).unlink()
        env["kach_vet.ai.chat"].search(mine).unlink()
        # carts go; placed orders and invoices are financial records KPRL must keep
        env["sale.order"].search(mine + [("kach_vet_app", "=", True), ("state", "=", "draft"),
                                         ("kach_vet_placed_on", "=", False)]).unlink()
        env["kach_vet.stock.alert"].search(mine).unlink()
        calls = env["kach_vet.call"].search(mine)
        calls._kach_vet_end()
        calls.unlink()
        appointments = env["kach_vet.appointment"].search(mine)
        appointments.filtered(lambda a: a.start > fields.Datetime.now())._kach_vet_cancel()
        # one still owed a refund stays until staff have paid it back
        appointments.filtered("refund_due").write({"note": False, "farm_id": False})
        appointments.filtered(lambda a: not a.refund_due).unlink()
        env["res.partner"].search([("parent_id", "=", partner.id), ("type", "=", "delivery")]).write(
            {"name": "Deleted address", "street": False, "street2": False, "phone": False, "kach_vet_lga": False,
             "active": False})
        env["kach_vet.preference"].search(mine).unlink()
        env["kach_vet.farm.member"].search(mine).unlink()
        env["kach_vet.event"].search(mine).write({"partner_id": False})
        if phone:
            env["kach_vet.otp"].search([("phone", "=", phone)]).unlink()
        devices = env["kach_vet.device"].search([("user_id", "in", users.ids)])
        devices.revoke()
        devices.unlink()

        gone = "deleted-%s" % secrets.token_hex(8)
        users.write({"login": gone, "password": secrets.token_urlsafe(32), "active": False})
        partner.write({
            "name": "Deleted user", "email": False, "phone": False, "mobile": False, "street": False, "street2": False,
            "city": False, "zip": False, "state_id": False, "image_1920": False, "comment": False,
            "kach_vet_phone": False, "kach_vet_lga": False, "kach_vet_type": False, "kach_vet_email_confirmed": False,
            "kach_vet_species_ids": [(5, 0, 0)], "kach_vet_keeps_pets": False, "kach_vet_has_farm": False,
            "active": False})
        self.env["kach_vet.audit"].sudo()._kach_vet_log("account_deleted", partner)
        self.write({"state": "done", "done_on": fields.Datetime.now()})

    @api.autovacuum
    def _gc_export_files(self):
        old = self.sudo().search([("kind", "=", "export"),
                                  ("done_on", "<", fields.Datetime.now() - timedelta(days=EXPORT_KEEP_DAYS))])
        old.attachment_ids.unlink()


def _plain(record, name):
    value = record[name]
    field = record._fields[name]
    if field.type == "many2one":
        return value.display_name or None
    if field.type in ("boolean", "integer", "float"):
        return value
    return value or None


class ResUsers(models.Model):
    _inherit = "res.users"

    def _update_last_login(self):
        result = super()._update_last_login()
        if self.env.user.share and self.env["kach_vet.data.request"]._kach_vet_cancel_deletion(self.env.user.partner_id):
            if request:
                request.kach_vet_deletion_cancelled = True  # the API tells the person
        return result


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    @classmethod
    def _authenticate(cls, endpoint):
        """A browser session signed out from Account → Devices ends on its next request."""
        ref = request.session.get("kach_vet_device")
        if ref and request.session.uid and not request.env["kach_vet.device"].sudo()._kach_vet_web_seen(ref):
            request.session.logout(keep_db=True)
            request.env = api.Environment(request.env.cr, None, request.session.context)
        return super()._authenticate(endpoint)
