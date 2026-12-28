from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from . import kach_vet_utils as u
from .kach_vet_farm import age_label

SEX = [("male", "Male"), ("female", "Female"), ("unknown", "Unknown")]
STATUS = [("active", "Active"), ("sold", "Sold"), ("deceased", "Deceased"),
          ("lost", "Lost"), ("transferred", "Transferred")]


class KachVetAnimal(models.Model):
    _name = "kach_vet.animal"
    _description = "Animal"
    _order = "name"

    name = fields.Char(required=True)
    tag_no = fields.Char("Tag / ID")
    partner_id = fields.Many2one("res.partner", "Owner", required=True, index=True,
                                 domain="[('kach_vet_type', '!=', False)]")
    farm_id = fields.Many2one("kach_vet.farm", domain="[('partner_id', '=', partner_id)]",
                              help="Leave empty for a pet or an animal kept outside a farm.")
    species_id = fields.Many2one("kach_vet.species", required=True)
    breed_id = fields.Many2one("kach_vet.breed", domain="[('species_id', '=', species_id)]")
    sex = fields.Selection(SEX, default="unknown", required=True)
    birth_date = fields.Date("Date of birth")
    age_label = fields.Char("Age", compute="_compute_age")
    weight = fields.Float("Latest weight (kg)", compute="_compute_health", store=True)
    allergy_ids = fields.One2many("kach_vet.allergy", "animal_id", "Allergy list")
    allergies = fields.Text(compute="_compute_allergies", store=True)
    care_notes = fields.Text("Recommended care")
    owner_notes = fields.Text("Owner's notes")
    status = fields.Selection(STATUS, default="active", required=True)
    image_1920 = fields.Image("Photo", max_width=1920, max_height=1920)
    attachment_ids = fields.Many2many("ir.attachment", "kach_vet_animal_attachment_rel", string="Documents / photos")
    record_ids = fields.One2many("kach_vet.health.record", "animal_id", "Health records")
    reminder_ids = fields.One2many("kach_vet.reminder", "animal_id")
    consultation_ids = fields.One2many("kach_vet.consultation", "animal_id")
    product_used_ids = fields.Many2many("product.template", compute="_compute_products_used", string="Products used")
    last_vaccination = fields.Date(compute="_compute_health", store=True)
    last_deworming = fields.Date(compute="_compute_health", store=True)
    recommended_product_ids = fields.Many2many("product.template", compute="_compute_recommended",
                                               string="Recommended KACH products")
    record_count = fields.Integer(compute="_compute_counts")
    consultation_count = fields.Integer(compute="_compute_counts")
    active = fields.Boolean(default=True)
    neutered = fields.Boolean("Neutered / spayed")
    age_estimate_months = fields.Integer("Estimated age (months)", help="Used when the date of birth is unknown.")
    age_estimate_date = fields.Date("Estimate made on", readonly=True)
    colour_markings = fields.Char("Colour and markings", size=120)
    status_date = fields.Date()
    status_note = fields.Text()
    client_uuid = fields.Char(copy=False, index=True)
    deleted_on = fields.Datetime(readonly=True, copy=False, help="Deleted by the owner; restorable for 30 days.")
    preview = fields.Html(compute="_compute_preview", sanitize=False)

    @api.onchange("farm_id")
    def _onchange_farm(self):
        if self.farm_id:
            self.species_id = self.farm_id.species_id or self.species_id

    _sql_constraints = [("client_uuid_uniq", "unique(client_uuid)", "This animal has already been saved.")]

    @api.depends("allergy_ids.substance", "allergy_ids.reaction", "allergy_ids.severity")
    def _compute_allergies(self):
        for rec in self:
            rec.allergies = ", ".join(
                a.substance + (" (%s)" % ", ".join(filter(None, [a.severity, a.reaction])) if a.severity or a.reaction else "")
                for a in rec.allergy_ids) or False

    def _kach_vet_age_days(self):
        self.ensure_one()
        today = fields.Date.context_today(self)
        if self.birth_date:
            return (today - self.birth_date).days
        if self.age_estimate_months:
            return int(self.age_estimate_months * 30.4) + (today - (self.age_estimate_date or today)).days
        return None

    @api.depends("birth_date", "age_estimate_months", "age_estimate_date")
    def _compute_age(self):
        today = fields.Date.context_today(self)
        for rec in self:
            if rec.birth_date or not rec.age_estimate_months:
                rec.age_label = age_label(rec.birth_date)
            else:  # the estimate keeps ageing from the day it was made
                since = relativedelta(today, rec.age_estimate_date or today)
                months = rec.age_estimate_months + since.years * 12 + since.months
                rec.age_label = (_("about %s years") % (months // 12)) if months >= 24 else _("about %s months") % months

    @api.constrains("birth_date")
    def _check_birth_date(self):
        for rec in self:
            if rec.birth_date and not fields.Date.to_date("1990-01-01") <= rec.birth_date <= fields.Date.context_today(rec):
                raise ValidationError(_("The date of birth must be between 1990 and today."))

    @api.constrains("tag_no", "partner_id")
    def _check_tag(self):
        for rec in self.filtered("tag_no"):
            other = self.sudo().search([("id", "!=", rec.id), ("partner_id", "=", rec.partner_id.id),
                                        ("tag_no", "=ilike", rec.tag_no.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_"))], limit=1)
            if other:
                raise ValidationError(_("You already have an animal with tag %s (%s).") % (rec.tag_no, other.name))

    @api.constrains("farm_id", "partner_id")
    def _check_farm_owner(self):
        for rec in self:
            if rec.farm_id and rec.farm_id.sudo().partner_id != rec.partner_id:
                raise ValidationError(_("That farm belongs to another customer."))

    def write(self, vals):
        # portal users can call write over RPC, where the record rule is only checked before the change
        if self.env.user.share and not self.env.su and "partner_id" in vals:
            raise AccessError(_("The owner of an animal cannot be changed."))
        if self.env.user.share and not self.env.su and "care_notes" in vals:
            raise AccessError(_("Only KPRL staff can set recommended care."))
        return super().write(vals)

    @api.depends("record_ids.record_type", "record_ids.weight", "record_ids.date")
    def _compute_health(self):
        for rec in self:
            recs = rec.record_ids.sorted("date", reverse=True)
            w = recs.filtered(lambda r: r.record_type == "weight" and r.weight)
            rec.weight = w[:1].weight if w else 0.0
            v = recs.filtered(lambda r: r.record_type == "vaccination")
            rec.last_vaccination = v[:1].date if v else False
            d = recs.filtered(lambda r: r.record_type == "deworming")
            rec.last_deworming = d[:1].date if d else False

    def _compute_recommended(self):
        Rule = self.env["kach_vet.recommendation.rule"]
        for rec in self:
            rec.recommended_product_ids = Rule._kach_vet_match(rec.species_id, birth_date=rec.birth_date).mapped("product_id")

    @api.depends("record_ids.product_id")
    def _compute_products_used(self):
        for rec in self:
            rec.product_used_ids = rec.record_ids.mapped("product_id")

    def _compute_counts(self):
        for rec in self:
            rec.record_count = len(rec.record_ids)
            rec.consultation_count = len(rec.consultation_ids)

    @api.depends("name", "tag_no", "partner_id", "species_id", "breed_id", "sex", "birth_date", "weight",
                 "allergies", "status", "record_ids", "reminder_ids.state", "reminder_ids.due_date")
    def _compute_preview(self):
        sexes, statuses = dict(SEX), dict(STATUS)
        colour = {"active": "green", "sold": "grey", "deceased": "red", "lost": "grey", "transferred": "grey"}
        for rec in self:
            out = u.head(rec.name, u.status(statuses.get(rec.status), colour.get(rec.status, "grey")),
                         "%s%s" % (rec.tag_no + " · " if rec.tag_no else "", rec.partner_id.name or "No owner"))
            out += u.tags_row([u.tag(rec.species_id.name, "blue"), u.tag(rec.breed_id.name), u.tag(sexes.get(rec.sex))])
            out += u.lines([
                ("Age", rec.age_label),
                ("Latest weight", ("%.2f kg" % rec.weight) if rec.weight else ""),
                ("Last vaccination", rec.last_vaccination and fields.Date.to_string(rec.last_vaccination)),
                ("Last deworming", rec.last_deworming and fields.Date.to_string(rec.last_deworming)),
                ("Farm", rec.farm_id.name),
            ])
            if rec.allergies:
                out += u.banner("Allergies: %s" % rec.allergies, "red")
            out += u.section("Coming up")
            due = rec.reminder_ids.filtered(lambda r: r.state in ("scheduled", "sent")).sorted("due_date")[:5]
            out += u.bullets(["%s · %s" % (fields.Date.to_string(r.due_date), r.name) for r in due], "No reminders")
            out += u.section("Health history")
            last = rec.record_ids.sorted("date", reverse=True)[:6]
            out += u.bullets(["%s · %s" % (fields.Date.to_string(r.date), r.display_name) for r in last], "No records yet")
            rec.preview = out

    def _action(self, model, name):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window", "name": name, "res_model": model, "view_mode": "tree,form",
            "domain": [("animal_id", "=", self.id)],
            "context": {"default_animal_id": self.id, "default_partner_id": self.partner_id.id},
        }

    def action_records(self):
        return self._action("kach_vet.health.record", _("Health records"))

    def action_consultations(self):
        return self._action("kach_vet.consultation", _("Consultations"))
