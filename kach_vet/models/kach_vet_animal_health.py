"""Records around an animal that KPRL staff curate or owners add (plan S7-S9)."""
from odoo import api, fields, models

SEVERITY = [("mild", "Mild"), ("moderate", "Moderate"), ("severe", "Severe")]


class KachVetAllergy(models.Model):
    _name = "kach_vet.allergy"
    _description = "Animal allergy"
    _order = "animal_id, id"
    _rec_name = "substance"

    animal_id = fields.Many2one("kach_vet.animal", required=True, index=True, ondelete="cascade")
    substance = fields.Char(required=True, size=80)
    reaction = fields.Char(size=200)
    severity = fields.Selection(SEVERITY)


class KachVetSymptom(models.Model):
    _name = "kach_vet.symptom"
    _description = "Symptom"
    _order = "name"

    name = fields.Char(required=True, translate=True)
    species_ids = fields.Many2many("kach_vet.species", string="Species", help="Empty: offered for every species.")
    emergency = fields.Boolean(help="The app tells the owner to call the vet line.")
    active = fields.Boolean(default=True)


class KachVetCareGuideline(models.Model):
    _name = "kach_vet.care.guideline"
    _description = "Recommended care"
    _order = "species_id, age_from_days, id"

    name = fields.Char("Advice", required=True, help="One line, e.g. what to do and at what age.")
    species_id = fields.Many2one("kach_vet.species", required=True)
    age_from_days = fields.Integer("From age (days)")
    age_to_days = fields.Integer("To age (days)", help="0 means no upper age.")
    state = fields.Selection([("draft", "Draft"), ("approved", "Approved")], default="draft", required=True)
    approved_by_id = fields.Many2one("res.users", readonly=True, copy=False)
    active = fields.Boolean(default=True)

    def action_approve(self):
        self.env["product.template"]._kach_vet_check_approver()
        self.write({"state": "approved", "approved_by_id": self.env.user.id})

    def action_draft(self):
        self.write({"state": "draft", "approved_by_id": False})

    def write(self, vals):
        # changed advice needs a new approval
        if {"name", "species_id", "age_from_days", "age_to_days"} & set(vals) and "state" not in vals:
            vals = dict(vals, state="draft", approved_by_id=False)
        return super().write(vals)

    @api.model
    def _kach_vet_for(self, species, age_days=None):
        """Approved advice for a species; limited to the animal's age when it is known."""
        found = self.sudo().search([("state", "=", "approved"), ("species_id", "=", species.id)])
        if age_days is None:
            return found
        return found.filtered(lambda g: g.age_from_days <= age_days and (not g.age_to_days or age_days <= g.age_to_days))
