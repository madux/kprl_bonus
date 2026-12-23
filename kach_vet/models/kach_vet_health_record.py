from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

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
    ("note", "Note"),
]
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

    @api.constrains("animal_id", "farm_id")
    def _check_subject(self):
        for rec in self:
            if not rec.animal_id and not rec.farm_id:
                raise ValidationError(_("A record must belong to an animal or a farm."))

    @api.constrains("count", "weight")
    def _check_values(self):
        for rec in self:
            if rec.count < 0 or rec.weight < 0:
                raise ValidationError(_("Counts and weights cannot be negative."))

    @api.depends("animal_id.partner_id", "farm_id.partner_id", "animal_id.species_id", "farm_id.species_id")
    def _compute_owner(self):
        for rec in self:
            subject = rec.animal_id or rec.farm_id
            rec.partner_id = subject.partner_id
            rec.species_id = subject.species_id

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

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._kach_vet_sync_reminder()
        return records

    def write(self, vals):
        res = super().write(vals)
        if {"next_due_date", "record_type", "product_id"} & set(vals):
            self._kach_vet_sync_reminder()
        return res

    def _kach_vet_sync_reminder(self):
        Reminder = self.env["kach_vet.reminder"]
        labels = dict(RECORD_TYPES)
        for rec in self:
            kind = REMINDER_FOR.get(rec.record_type)
            if not rec.next_due_date or not kind:
                if rec.reminder_id and rec.reminder_id.state == "scheduled":
                    rec.reminder_id.state = "cancelled"
                continue
            name = _("%s due") % (rec.product_id.name or labels[rec.record_type])
            subject = rec.animal_id.name or rec.farm_id.name
            vals = {
                "name": "%s · %s" % (name, subject),
                "reminder_type": kind,
                "due_date": rec.next_due_date,
                "animal_id": rec.animal_id.id,
                "farm_id": rec.farm_id.id,
                "partner_id": rec.partner_id.id,
                "product_id": rec.product_id.id,
                "record_id": rec.id,
            }
            if rec.reminder_id and rec.reminder_id.state in ("scheduled", "sent"):
                rec.reminder_id.write(vals)
            else:
                rec.reminder_id = Reminder.create(vals)
