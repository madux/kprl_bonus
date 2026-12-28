from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

RECORD_TYPES = [
    ("vaccination", "Vaccination"),
    ("deworming", "Deworming"),
    ("medication", "Medication"),
    ("disease", "Disease / health event"),
    ("weight", "Weight / performance"),
    ("mortality", "Mortality"),
    ("visit", "Farm visit"),
    ("intervention", "Technical intervention"),
    ("consultation", "Consultation outcome"),
    ("checkup", "Check-up"),
    ("note", "Note"),
]
ROUTES = [("oral", "Oral"), ("im", "Injection (IM)"), ("sc", "Injection (SC)"), ("iv", "Injection (IV)"),
          ("water", "Drinking water"), ("feed", "Feed"), ("topical", "Topical"), ("spray", "Spray"), ("eye", "Eye drop")]
GIVEN_BY = [("self", "Me"), ("vet", "Vet"), ("staff", "Farm staff")]
FREQUENCY = [("once", "Once"), ("daily", "Once daily"), ("twice", "Twice daily"), ("hours", "Every N hours"), ("days", "Every N days")]
# fields only KPRL staff may set; portal users can reach create/write over RPC
STAFF_FIELDS = {"done_by_id", "consultation_id", "reminder_id", "source"}
# record type -> reminder type created from next_due_date
REMINDER_FOR = {"vaccination": "vaccination", "deworming": "deworming", "medication": "medication",
                "visit": "care", "intervention": "care", "disease": "follow_up", "consultation": "follow_up"}


class KachVetHealthRecord(models.Model):
    _name = "kach_vet.health.record"
    _description = "Health / production record"
    _order = "date desc, id desc"
    _rec_name = "summary"

    summary = fields.Char(compute="_compute_summary", store=True)
    record_type = fields.Selection(RECORD_TYPES, string="Type", required=True, default="vaccination")
    date = fields.Date(required=True, default=fields.Date.context_today)
    animal_id = fields.Many2one("kach_vet.animal", index=True, ondelete="cascade")
    farm_id = fields.Many2one("kach_vet.farm", index=True, ondelete="cascade")
    unit_id = fields.Many2one("kach_vet.unit", "Flock / herd", index=True, ondelete="cascade")
    partner_id = fields.Many2one("res.partner", "Owner", compute="_compute_owner", store=True, index=True)
    species_id = fields.Many2one("kach_vet.species", compute="_compute_owner", store=True)
    product_id = fields.Many2one("product.template", "Product used",
                                 domain="[('kach_vet_is_vet_product', '=', True)]")
    dose = fields.Char("Dose / administration")
    count = fields.Integer("Number of animals", help="Animals treated, or animals lost for a mortality record.")
    weight = fields.Float("Weight (kg)", help="Animal weight, or flock average weight.")
    condition = fields.Char("Disease / condition")
    notes = fields.Text()
    next_due_date = fields.Date("Next due", help="Creates a reminder for the owner.")
    done_by_id = fields.Many2one("hr.employee", "Recorded by / vet")
    consultation_id = fields.Many2one("kach_vet.consultation", ondelete="set null")
    reminder_id = fields.Many2one("kach_vet.reminder", readonly=True, copy=False)
    attachment_ids = fields.Many2many("ir.attachment", "kach_vet_record_attachment_rel", string="Photos / documents")
    product_free_text = fields.Char("Other product (not KPRL)")
    route = fields.Selection(ROUTES)
    batch_number = fields.Char()
    given_by = fields.Selection(GIVEN_BY)
    vet_name = fields.Char("Vet / staff name")
    source = fields.Selection([("user", "Owner"), ("vet", "Vet / staff"), ("import", "Import")], default="vet", required=True)
    client_uuid = fields.Char(copy=False, index=True)
    symptom_ids = fields.Many2many("kach_vet.symptom", string="Symptoms")
    frequency = fields.Selection(FREQUENCY, "How often")
    frequency_interval = fields.Integer("N (hours or days)")
    duration_days = fields.Integer("For how many days")
    end_date = fields.Date("Treatment ends", compute="_compute_end_date", store=True)
    withdrawal_end_date = fields.Date("Withdrawal ends", compute="_compute_end_date", store=True,
                                      help="From the product's withdrawal days. Empty: check the label.")

    _sql_constraints = [("client_uuid_uniq", "unique(client_uuid)", "This record has already been saved.")]

    @api.depends("record_type", "date", "duration_days", "product_id", "species_id", "product_id.kach_vet_version_id")
    def _compute_end_date(self):
        for rec in self:
            last = rec.date
            if rec.record_type == "medication" and rec.duration_days > 1 and rec.date:
                last = rec.date + timedelta(days=rec.duration_days - 1)
            rec.end_date = last if rec.record_type == "medication" else False
            product = rec.product_id
            # only the approved version may drive a withdrawal date, and only for food animals
            approved = (product.sudo().kach_vet_version_id.data or {}) if product else {}
            days = max(approved.get("withdrawal_%s_days" % key) or 0 for key in ("meat", "milk", "egg"))
            food = rec.species_id.code not in ("dog", "cat")
            uses = rec.record_type in ("medication", "deworming", "vaccination")
            rec.withdrawal_end_date = last + timedelta(days=days) if uses and food and days and last else False

    @api.constrains("date", "animal_id")
    def _check_date(self):
        for rec in self:
            born = rec.animal_id.birth_date
            if born and rec.date < born:
                raise ValidationError(_("This date is before %s was born (%s).") % (rec.animal_id.name, born.strftime("%d %b %Y")))

    @api.constrains("animal_id", "farm_id")
    def _check_subject(self):
        for rec in self:
            if not rec.animal_id and not rec.farm_id:
                raise ValidationError(_("A record must belong to an animal or a farm."))

    @api.constrains("unit_id", "farm_id")
    def _check_unit(self):
        for rec in self:
            if rec.unit_id and rec.unit_id.sudo().farm_id != rec.farm_id:
                raise ValidationError(_("That flock or herd is not on this farm."))

    @api.constrains("count", "weight")
    def _check_values(self):
        for rec in self:
            if rec.count < 0 or rec.weight < 0:
                raise ValidationError(_("Counts and weights cannot be negative."))

    @api.depends("animal_id.partner_id", "farm_id.partner_id", "animal_id.species_id", "farm_id.species_id", "unit_id.species_id")
    def _compute_owner(self):
        for rec in self:
            subject = rec.animal_id or rec.farm_id
            rec.partner_id = subject.partner_id
            rec.species_id = rec.unit_id.species_id or subject.species_id

    @api.depends("record_type", "product_id", "condition", "count", "weight")
    def _compute_summary(self):
        labels = dict(RECORD_TYPES)
        for rec in self:
            bits = [labels.get(rec.record_type, "")]
            if rec.product_id:
                bits.append(rec.product_id.name)
            if rec.condition:
                bits.append(rec.condition)
            if rec.record_type == "mortality" and rec.count:
                bits.append(_("%s lost") % rec.count)
            if rec.record_type == "weight" and rec.weight:
                bits.append("%.2f kg" % rec.weight)
            rec.summary = " · ".join(b for b in bits if b)

    def _kach_vet_check_portal(self, vals):
        if self.env.user.share and not self.env.su and STAFF_FIELDS & set(vals) - {"source"}:
            raise AccessError(_("Only KPRL staff can set these fields."))
        if self.env.user.share and not self.env.su and vals.get("source", "user") != "user":
            raise AccessError(_("Only KPRL staff can set these fields."))

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.user.share and not self.env.su:
            for vals in vals_list:
                self._kach_vet_check_portal(vals)
                vals["source"] = "user"
        records = super().create(vals_list)
        records._kach_vet_sync_reminder()
        return records

    def unlink(self):
        self.check_access_rights("unlink")
        self.check_access_rule("unlink")
        self.env["kach_vet.reminder"].sudo().search([("record_id", "in", self.ids), ("state", "in", ("scheduled", "sent"))]).action_cancel()
        return super().unlink()

    def write(self, vals):
        self._kach_vet_check_portal(vals)
        res = super().write(vals)
        if {"next_due_date", "record_type", "product_id"} & set(vals):
            self._kach_vet_sync_reminder()
        return res

    def _kach_vet_sync_reminder(self):
        # sudo: owners can read reminders and products but not write them; every value comes from the record
        Reminder = self.env["kach_vet.reminder"].sudo()
        labels = dict(RECORD_TYPES)
        for rec in self.sudo():
            kind = REMINDER_FOR.get(rec.record_type)
            if not rec.next_due_date or not kind:
                if rec.reminder_id and rec.reminder_id.state == "scheduled":
                    rec.reminder_id.state = "cancelled"
                continue
            name = _("%s due") % (rec.product_id.name or rec.product_free_text or labels[rec.record_type])
            subject = rec.animal_id.name or rec.unit_id.name or rec.farm_id.name
            vals = {
                "name": "%s · %s" % (name, subject),
                "reminder_type": kind,
                "due_date": rec.next_due_date,
                "animal_id": rec.animal_id.id,
                "farm_id": rec.farm_id.id,
                "unit_id": rec.unit_id.id,
                "partner_id": rec.partner_id.id,
                "product_id": rec.product_id.id,
                "record_id": rec.id,
                "source": "vet" if rec.source == "vet" else "user",
            }
            if rec.reminder_id and rec.reminder_id.state in ("scheduled", "sent"):
                rec.reminder_id.write(vals)
            else:
                rec.reminder_id = Reminder.create(vals)
