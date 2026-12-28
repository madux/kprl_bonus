"""Flocks, herds and pens on a farm, their daily records, vaccination programmes and the farm team (plan S10-S14)."""
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

PURPOSES = [("broiler", "Broilers"), ("layer", "Layers"), ("breeder", "Breeders"), ("cockerel", "Cockerels"),
            ("fattening", "Fattening"), ("breeding", "Breeding"), ("dairy", "Dairy"), ("weaner", "Weaners"),
            ("grower", "Growers"), ("other", "Other")]
POULTRY_PURPOSES = ("broiler", "layer", "breeder", "cockerel")
CLOSE_REASONS = [("sold", "Sold out"), ("disease", "Depopulated after disease"), ("moved", "Moved"), ("other", "Other")]
MORTALITY_CAUSES = [("unknown", "Unknown"), ("disease", "Suspected disease"), ("smothering", "Smothering / crushing"),
                    ("heat", "Heat stress"), ("predator", "Predator"), ("injury", "Injury"), ("other", "Other")]
ROLES = [("manager", "Manager"), ("worker", "Worker"), ("viewer", "Viewer")]


def check_purpose(purpose, species):
    """An audience such as Broilers needs a bird among its species, and Dairy something else."""
    if purpose and not species.filtered(lambda s: (s.kind == "poultry") == (purpose in POULTRY_PURPOSES)):
        raise ValidationError(_("%s does not go with the species you chose.") % dict(PURPOSES)[purpose])


class KachVetUnit(models.Model):
    _name = "kach_vet.unit"
    _description = "Flock / herd / pen"
    _order = "status, start_date desc, id desc"

    name = fields.Char(required=True)
    farm_id = fields.Many2one("kach_vet.farm", required=True, index=True, ondelete="cascade")
    partner_id = fields.Many2one(related="farm_id.partner_id", store=True, index=True)
    species_id = fields.Many2one("kach_vet.species", required=True)
    breed_id = fields.Many2one("kach_vet.breed", domain="[('species_id', '=', species_id)]")
    purpose = fields.Selection(PURPOSES)
    production_stage = fields.Selection(lambda self: self._stages(), string="Production stage")
    house_label = fields.Char("House or pen")
    start_date = fields.Date("Placed / arrived")
    age_at_start_days = fields.Integer("Age on arrival (days)", default=1)
    initial_count = fields.Integer("Number placed")
    supplier = fields.Char("Supplier or hatchery")
    feed_brand = fields.Char()
    status = fields.Selection([("active", "Active"), ("closed", "Closed")], default="active", required=True)
    close_date = fields.Date()
    close_reason = fields.Selection(CLOSE_REASONS)
    daily_ids = fields.One2many("kach_vet.farm.record", "unit_id", "Daily records")
    record_ids = fields.One2many("kach_vet.health.record", "unit_id", "Health records")
    mortality = fields.Integer(compute="_compute_counts", store=True)
    headcount_current = fields.Integer("Alive", compute="_compute_counts", store=True)
    mortality_rate = fields.Float("Mortality %", compute="_compute_counts", store=True, digits=(5, 2))
    avg_weight = fields.Float("Latest average weight (kg)", compute="_compute_counts", store=True)
    client_uuid = fields.Char(copy=False, index=True)

    _sql_constraints = [("client_uuid_uniq", "unique(client_uuid)", "This flock has already been saved.")]

    def _stages(self):
        from .kach_vet_farm import STAGES
        return STAGES

    @api.depends("initial_count", "daily_ids.mortality", "daily_ids.culls", "daily_ids.sold", "daily_ids.added",
                 "daily_ids.avg_weight_g", "daily_ids.date", "record_ids.record_type", "record_ids.count",
                 "record_ids.weight", "record_ids.date")
    def _compute_counts(self):
        for unit in self:
            days, records = unit.daily_ids, unit.record_ids
            health_deaths = sum(records.filtered(lambda r: r.record_type == "mortality").mapped("count"))
            dead = sum(days.mapped("mortality")) + health_deaths
            unit.mortality = dead
            unit.headcount_current = max(unit.initial_count + sum(days.mapped("added")) - dead
                                         - sum(days.mapped("culls")) - sum(days.mapped("sold")), 0)
            placed = unit.initial_count + sum(days.mapped("added"))
            unit.mortality_rate = dead * 100.0 / placed if placed else 0.0
            weights = [(d.date, d.avg_weight_g / 1000.0) for d in days if d.avg_weight_g]
            weights += [(r.date, r.weight) for r in records if r.record_type == "weight" and r.weight]
            unit.avg_weight = max(weights)[1] if weights else 0.0

    @api.constrains("initial_count", "age_at_start_days", "start_date")
    def _check_values(self):
        for unit in self:
            if not 0 <= unit.initial_count <= 500000 or unit.age_at_start_days < 0:
                raise ValidationError(_("The number placed must be between 1 and 500,000."))
            if unit.start_date and unit.start_date > fields.Date.context_today(unit):
                raise ValidationError(_("The date placed cannot be in the future."))

    def _kach_vet_age_days(self, on=None):
        self.ensure_one()
        if not self.start_date:
            return None
        return ((on or fields.Date.context_today(self)) - self.start_date).days + self.age_at_start_days


class KachVetFarmRecord(models.Model):
    _name = "kach_vet.farm.record"
    _description = "Daily farm record"
    _order = "date desc, id desc"

    unit_id = fields.Many2one("kach_vet.unit", required=True, index=True, ondelete="cascade")
    date = fields.Date(required=True, default=fields.Date.context_today)
    mortality = fields.Integer("Deaths")
    mortality_cause = fields.Selection(MORTALITY_CAUSES)
    culls = fields.Integer()
    sold = fields.Integer()
    added = fields.Integer()
    feed_kg = fields.Float("Feed used (kg)")
    water_litres = fields.Float("Water (litres)")
    eggs_collected = fields.Integer()
    eggs_cracked = fields.Integer("Cracked / broken")
    avg_weight_g = fields.Float("Average weight (g)")
    weighed_count = fields.Integer("Birds weighed")
    notes = fields.Text()
    logged_by_id = fields.Many2one("res.partner", "Logged by", readonly=True)

    _sql_constraints = [("unit_date_uniq", "unique(unit_id, date)", "There is already a record for this day.")]

    @api.constrains("mortality", "culls", "sold", "added", "feed_kg", "water_litres", "eggs_collected", "eggs_cracked", "avg_weight_g")
    def _check_values(self):
        for rec in self:
            if min(rec.mortality, rec.culls, rec.sold, rec.added, rec.feed_kg, rec.water_litres,
                   rec.eggs_collected, rec.eggs_cracked, rec.avg_weight_g) < 0:
                raise ValidationError(_("Daily record numbers cannot be negative."))


class KachVetFarmMember(models.Model):
    _name = "kach_vet.farm.member"
    _description = "Farm team member"
    _order = "farm_id, id"

    farm_id = fields.Many2one("kach_vet.farm", required=True, index=True, ondelete="cascade")
    partner_id = fields.Many2one("res.partner", index=True, help="Set when the invitation is accepted.")
    phone = fields.Char(required=True)
    role = fields.Selection(ROLES, required=True, default="worker")
    state = fields.Selection([("invited", "Invited"), ("active", "Active")], default="invited", required=True)
    token = fields.Char(copy=False, index=True, groups="base.group_system")
    expires = fields.Datetime()


class KachVetProgramme(models.Model):
    _name = "kach_vet.programme"
    _description = "Vaccination programme"
    _order = "species_id, name"

    name = fields.Char(required=True)
    species_id = fields.Many2one("kach_vet.species", required=True)
    purpose = fields.Selection(PURPOSES, help="Empty: any purpose.")
    line_ids = fields.One2many("kach_vet.programme.line", "programme_id", "Schedule")
    state = fields.Selection([("draft", "Draft"), ("approved", "Approved")], default="draft", required=True)
    approved_by_id = fields.Many2one("res.users", readonly=True, copy=False)
    active = fields.Boolean(default=True)

    def action_approve(self):
        self.env["product.template"]._kach_vet_check_approver()
        if any(not p.line_ids for p in self):
            raise ValidationError(_("Add the schedule before approving."))
        self.write({"state": "approved", "approved_by_id": self.env.user.id})

    def action_draft(self):
        self.write({"state": "draft", "approved_by_id": False})

    def write(self, vals):
        if {"species_id", "purpose", "line_ids"} & set(vals) and "state" not in vals:
            vals = dict(vals, state="draft", approved_by_id=False)
        return super().write(vals)


class KachVetProgrammeLine(models.Model):
    _name = "kach_vet.programme.line"
    _description = "Programme line"
    _order = "programme_id, day_of_age, id"

    programme_id = fields.Many2one("kach_vet.programme", required=True, ondelete="cascade")
    day_of_age = fields.Integer("Day of age", required=True)
    name = fields.Char("Vaccine or product", required=True)
    route = fields.Char()
    notes = fields.Char()

    def _kach_vet_date(self, unit):
        return unit.start_date + timedelta(days=self.day_of_age - unit.age_at_start_days)
