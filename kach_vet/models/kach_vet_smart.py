"""Smart reminders: a flock without daily records, and KPRL's advice when a season starts."""
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .kach_vet_product import APPROVER_GROUP
from .kach_vet_reminder import TZ
from .kach_vet_unit import PURPOSES, check_purpose

FIRST_HOUR, LAST_HOUR = 7, 20  # Nigeria time
SAME_OCCURRENCE = timedelta(days=90)  # the recorded start of a season may differ from the usual month


def _app_users(partners):
    """Customers who use the app and accepted data protection."""
    return partners.filtered(lambda p: p.active and p.kach_vet_consent and p.user_ids.filtered("share"))


class KachVetPreference(models.Model):
    _inherit = "kach_vet.preference"

    missing_record = fields.Boolean("Remind me when daily records are missing", default=True)
    season_advice = fields.Boolean("Advice when a season starts", default=True)


class KachVetUnit(models.Model):
    _inherit = "kach_vet.unit"

    missing_told_for = fields.Date(readonly=True, copy=False, help="Last recorded day when the gap after it was reported.")

    @api.model
    def _kach_vet_missing_records(self):
        """One alert per gap: the wanted number of whole days have passed without a daily record."""
        days = int(self.env["ir.config_parameter"].sudo().get_param("kach_vet.missing_record_days", 2))
        if days <= 0:
            return
        today = fields.Date.context_today(self)
        units = self.search([("status", "=", "active"), ("farm_id.active", "=", True), ("farm_id.deleted_on", "=", False)])
        last = {unit: date for unit, date in self.env["kach_vet.farm.record"]._read_group(
            [("unit_id", "in", units.ids)], ["unit_id"], ["date:max"])}
        gaps = {}
        for unit in units:
            since = last.get(unit) or fields.Datetime.context_timestamp(unit, unit.create_date).date()
            if (today - since).days <= days or (unit.missing_told_for and unit.missing_told_for >= since):
                continue
            if unit.farm_id.partner_id._kach_vet_quiet_now():
                continue  # a later run tells them
            gaps.setdefault(unit.farm_id, []).append((unit, since))
        for farm, rows in gaps.items():
            managers = farm.member_ids.filtered(lambda m: m.state == "active" and m.role == "manager").partner_id
            partners = _app_users(farm.partner_id | managers).filtered(lambda p: p._kach_vet_preference().missing_record)
            how = {unit: _("since %s") % since.strftime("%a %d %b") if unit in last else _("yet") for unit, since in rows}
            hint = _("You can still log today. To stop these reminders, open Account, Notification settings.")
            if len(rows) == 1:
                unit = rows[0][0]
                partners._kach_vet_notify(_("%s: no daily record %s") % (unit.name, how[unit]), hint, unit, "reminder")
            else:
                names = ", ".join("%s %s" % (unit.name, text) for unit, text in how.items())
                partners._kach_vet_notify(_("%s: daily records are missing") % farm.name,
                                          _("No record: %s.") % names + " " + hint, farm, "reminder")
            for unit, since in rows:
                unit.missing_told_for = since


class KachVetSeason(models.Model):
    _inherit = "kach_vet.season"

    def _kach_vet_start(self, day):
        """First day of the season running on `day`; None when it is not running. Recorded dates win."""
        self.ensure_one()
        if not self._kach_vet_in_force(day):
            return None
        period = self.period_ids.filtered(lambda p: p.date_start <= day <= p.date_end)[:1]
        return period.date_start if period else self._kach_vet_window(day)[0]


class KachVetSeasonAdvice(models.Model):
    _name = "kach_vet.season.advice"
    _description = "Season advice"
    _order = "season_id, id"

    name = fields.Char("Title", required=True, size=80)
    message = fields.Text(required=True)
    season_id = fields.Many2one("kach_vet.season", required=True, ondelete="restrict")
    species_ids = fields.Many2many("kach_vet.species", "kach_vet_season_advice_species_rel", string="For customers who keep")
    purpose = fields.Selection(PURPOSES, "Only for", help="Empty: every kind of flock, herd and animal of these species.")
    article_id = fields.Many2one("kach_vet.article", "Read more", ondelete="set null",
                                 domain="[('version_id', '!=', False), ('state', '!=', 'archived')]")
    state = fields.Selection([("draft", "Draft"), ("approved", "Approved"), ("retired", "Retired")],
                             default="draft", required=True, copy=False)
    last_editor_id = fields.Many2one("res.users", "Last edited by", readonly=True, copy=False)
    approved_by_id = fields.Many2one("res.users", "Approved by", readonly=True, copy=False)
    sent_on = fields.Date("Last sent", readonly=True, copy=False)
    sent_count = fields.Integer("Sent to", readonly=True, copy=False)
    reach = fields.Integer("Customers it would reach", compute="_compute_reach")

    @api.constrains("purpose", "species_ids")
    def _check_audience(self):
        for rec in self:
            check_purpose(rec.purpose, rec.species_ids)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals.update(state="draft", approved_by_id=False, last_editor_id=self.env.uid)
        return super().create(vals_list)

    def write(self, vals):
        if {"state", "approved_by_id", "sent_on"} & set(vals) and not self.env.su:
            raise UserError(_("Use the buttons to approve or retire advice."))
        if {"name", "message", "season_id", "species_ids", "purpose", "article_id"} & set(vals):
            # every change needs a new approval
            self.check_access_rights("write")
            super(KachVetSeasonAdvice, self.sudo()).write({"state": "draft", "approved_by_id": False, "last_editor_id": self.env.uid})
        return super().write(vals)

    def action_approve(self):
        if not self.env.user.has_group(APPROVER_GROUP):
            raise UserError(_("Only KPRL technical approvers can approve season advice."))
        for rec in self:
            if not self.env.su and rec.last_editor_id == self.env.user:
                raise UserError(_("Someone other than the last editor must approve this."))
            if not rec.species_ids:
                raise ValidationError(_("Choose which animals this advice is for."))
        self.sudo().write({"state": "approved", "approved_by_id": self.env.uid})  # sudo: checked above

    def action_draft(self):
        self.check_access_rights("write")
        self.sudo().write({"state": "draft", "approved_by_id": False})  # sudo: checked above

    def action_retire(self):
        self.check_access_rights("write")
        self.sudo().write({"state": "retired"})  # sudo: checked above

    def _kach_vet_audience(self):
        """Owners of an active flock, herd or animal this advice is about."""
        self.ensure_one()
        keeps = [("species_id", "in", self.species_ids.ids), ("status", "=", "active")]
        # sudo: the audience must not depend on who is looking
        units = self.env["kach_vet.unit"].sudo().search(
            keeps + [("farm_id.deleted_on", "=", False)] + ([("purpose", "=", self.purpose)] if self.purpose else []))
        animals = self.env["kach_vet.animal"].sudo().search(keeps if not self.purpose else [(0, "=", 1)])  # purpose belongs to flocks and herds
        return _app_users(units.partner_id | animals.partner_id).filtered(lambda p: p._kach_vet_preference().season_advice)

    @api.depends("species_ids", "purpose")
    def _compute_reach(self):
        for rec in self:
            rec.reach = len(rec._kach_vet_audience())

    @api.model
    def _kach_vet_send_due(self):
        """Once per season: when it starts, or on the first run after a later approval."""
        today = fields.Date.context_today(self)
        for rec in self.search([("state", "=", "approved")]):
            start = rec.season_id._kach_vet_start(today)
            if not start or (rec.sent_on and rec.sent_on > start - SAME_OCCURRENCE):
                continue
            partners = rec._kach_vet_audience()
            keep = dict(rec._fields["purpose"].selection).get(rec.purpose) if rec.purpose else ", ".join(rec.species_ids.mapped("name"))
            why = _("You get this at the start of the %s because you keep: %s.") % (rec.season_id.name.lower(), keep)
            article = rec.article_id if rec.article_id.version_id and rec.article_id.state != "archived" else None
            partners._kach_vet_notify(rec.name, "%s %s" % (rec.message, why), article, "reminder")
            rec.write({"sent_on": today, "sent_count": len(partners)})

    @api.model
    def _cron_kach_vet_smart(self):
        """Every hour, in the daytime only."""
        self = self.sudo().with_context(tz=TZ.zone)
        if FIRST_HOUR <= fields.Datetime.context_timestamp(self, fields.Datetime.now()).hour < LAST_HOUR:
            self.env["kach_vet.unit"]._kach_vet_missing_records()
            self._kach_vet_send_due()
