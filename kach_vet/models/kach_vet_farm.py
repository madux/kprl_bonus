from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from . import kach_vet_utils as u

STAGES = [
    ("brooding", "Brooding"), ("growing", "Growing / rearing"), ("laying", "Laying"), ("broiler", "Broiler finishing"),
    ("breeding", "Breeding"), ("weaning", "Weaning"), ("fattening", "Fattening"), ("lactation", "Lactation"),
    ("dry", "Dry period"), ("other", "Other"),
]


def age_label(start, end=None):
    if not start:
        return ""
    end = end or fields.Date.today()
    days = (end - start).days
    if days < 0:
        return ""
    if days < 70:
        return _("%s weeks") % (days // 7) if days >= 14 else _("%s days") % days
    d = relativedelta(end, start)
    if d.years:
        return _("%s y %s m") % (d.years, d.months)
    return _("%s months") % d.months


class KachVetFarm(models.Model):
    _name = "kach_vet.farm"
    _description = "Farm / flock / herd"
    _order = "name"

    name = fields.Char("Farm / flock name", required=True)
    code = fields.Char("Reference", copy=False, readonly=True, default="New")
    partner_id = fields.Many2one("res.partner", "Owner", required=True, index=True,
                                 domain="[('kach_vet_type', '!=', False)]")
    species_id = fields.Many2one("kach_vet.species", required=True)
    group_unit = fields.Char(related="species_id.group_unit")
    breed_id = fields.Many2one("kach_vet.breed", domain="[('species_id', '=', species_id)]")
    production_stage = fields.Selection(STAGES)
    placement_date = fields.Date("Placed / started on", help="Date the current batch was placed; drives the age.")
    age_label = fields.Char("Age", compute="_compute_age")
    headcount_initial = fields.Integer("Animals placed", required=True, default=0)
    mortality = fields.Integer(compute="_compute_health", store=True)
    headcount_current = fields.Integer("Current headcount", compute="_compute_health", store=True)
    mortality_rate = fields.Float("Mortality %", compute="_compute_health", store=True, digits=(5, 2))
    avg_weight = fields.Float("Latest average weight (kg)", compute="_compute_health", store=True)
    last_visit = fields.Date(compute="_compute_health", store=True)
    street = fields.Char()
    city = fields.Char("Town / LGA")
    state_id = fields.Many2one("res.country.state", domain="[('country_id', '=?', country_id)]")
    country_id = fields.Many2one("res.country", default=lambda self: self.env.company.country_id)
    latitude = fields.Float(digits=(10, 7))
    longitude = fields.Float(digits=(10, 7))
    feed_info = fields.Text("Feed information")
    vaccination_programme = fields.Text()
    rep_id = fields.Many2one("hr.employee", "Technical rep")
    image_1920 = fields.Image("Farm record picture", max_width=1920, max_height=1920)
    attachment_ids = fields.Many2many("ir.attachment", "kach_vet_farm_attachment_rel", string="Documents / photos")
    record_ids = fields.One2many("kach_vet.health.record", "farm_id", "Health & production records")
    reminder_ids = fields.One2many("kach_vet.reminder", "farm_id")
    consultation_ids = fields.One2many("kach_vet.consultation", "farm_id")
    animal_ids = fields.One2many("kach_vet.animal", "farm_id", "Individually tagged animals")
    product_used_ids = fields.Many2many("product.template", compute="_compute_products_used", string="Products used")
    record_count = fields.Integer(compute="_compute_counts")
    consultation_count = fields.Integer(compute="_compute_counts")
    reminder_count = fields.Integer(compute="_compute_counts")
    active = fields.Boolean(default=True)
    preview = fields.Html(compute="_compute_preview", sanitize=False)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("code", "New") == "New":
                vals["code"] = self.env["ir.sequence"].next_by_code("kach_vet.farm") or "New"
        return super().create(vals_list)

    @api.constrains("headcount_initial")
    def _check_headcount(self):
        if any(f.headcount_initial < 0 for f in self):
            raise ValidationError(_("The number of animals placed cannot be negative."))

    @api.depends("placement_date")
    def _compute_age(self):
        for rec in self:
            rec.age_label = age_label(rec.placement_date)

    @api.depends("headcount_initial", "record_ids.record_type", "record_ids.count", "record_ids.weight",
                 "record_ids.date")
    def _compute_health(self):
        for rec in self:
            recs = rec.record_ids
            dead = sum(recs.filtered(lambda r: r.record_type == "mortality").mapped("count"))
            rec.mortality = dead
            rec.headcount_current = max(rec.headcount_initial - dead, 0)
            rec.mortality_rate = (dead * 100.0 / rec.headcount_initial) if rec.headcount_initial else 0.0
            weights = recs.filtered(lambda r: r.record_type == "weight" and r.weight).sorted("date", reverse=True)
            rec.avg_weight = weights[:1].weight if weights else 0.0
            visits = recs.filtered(lambda r: r.record_type == "visit").sorted("date", reverse=True)
            rec.last_visit = visits[:1].date if visits else False

    @api.depends("record_ids.product_id")
    def _compute_products_used(self):
        for rec in self:
            rec.product_used_ids = rec.record_ids.mapped("product_id")

    def _compute_counts(self):
        for rec in self:
            rec.record_count = len(rec.record_ids)
            rec.consultation_count = len(rec.consultation_ids)
            rec.reminder_count = len(rec.reminder_ids.filtered(lambda r: r.state in ("scheduled", "sent")))

    @api.depends("name", "code", "partner_id", "species_id", "breed_id", "production_stage", "placement_date",
                 "headcount_initial", "headcount_current", "mortality_rate", "avg_weight", "last_visit",
                 "record_ids", "reminder_ids.state", "reminder_ids.due_date")
    def _compute_preview(self):
        stages = dict(STAGES)
        for rec in self:
            colour = "red" if rec.mortality_rate >= 5 else "amber" if rec.mortality_rate >= 2 else "green"
            out = u.head(rec.name, u.tag(rec.code), "%s · %s" % (rec.partner_id.name or "No owner", rec.city or ""))
            out += u.tags_row([u.tag(rec.species_id.name, "rose"), u.tag(rec.breed_id.name),
                               u.tag(stages.get(rec.production_stage), "blue")])
            out += u.lines([
                ("Age", rec.age_label),
                ("Placed", rec.headcount_initial),
                ("Mortality", "%s (%.1f%%)" % (rec.mortality, rec.mortality_rate)),
                ("Latest average weight", ("%.2f kg" % rec.avg_weight) if rec.avg_weight else ""),
                ("Last farm visit", rec.last_visit and fields.Date.to_string(rec.last_visit)),
            ], total=("Current headcount", rec.headcount_current))
            if rec.mortality_rate >= 5:
                out += u.banner("Mortality is at %.1f%%. Consider a technical visit." % rec.mortality_rate, "red")
            out += u.section("Coming up")
            due = rec.reminder_ids.filtered(lambda r: r.state in ("scheduled", "sent")).sorted("due_date")[:5]
            out += u.bullets(["%s · %s" % (fields.Date.to_string(r.due_date), r.name) for r in due], "No reminders")
            out += u.section("Latest records")
            last = rec.record_ids.sorted("date", reverse=True)[:5]
            out += u.bullets(["%s · %s" % (fields.Date.to_string(r.date), r.display_name) for r in last], "No records yet")
            out += u.tags_row([u.tag("Mortality %.1f%%" % rec.mortality_rate, colour)])
            rec.preview = out

    def _action(self, model, name, ctx_field):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window", "name": name, "res_model": model, "view_mode": "tree,form",
            "domain": [(ctx_field, "=", self.id)],
            "context": {"default_%s" % ctx_field: self.id, "default_partner_id": self.partner_id.id},
        }

    def action_records(self):
        return self._action("kach_vet.health.record", _("Records"), "farm_id")

    def action_consultations(self):
        return self._action("kach_vet.consultation", _("Consultations"), "farm_id")

    def action_reminders(self):
        return self._action("kach_vet.reminder", _("Reminders"), "farm_id")

