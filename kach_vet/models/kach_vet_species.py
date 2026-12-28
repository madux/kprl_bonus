from odoo import fields, models


class KachVetSpecies(models.Model):
    _name = "kach_vet.species"
    _description = "Species"
    _order = "sequence, name"

    name = fields.Char(required=True, translate=True)
    code = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    kind = fields.Selection(
        [("poultry", "Poultry"), ("livestock", "Livestock"), ("companion", "Companion animal"), ("other", "Other")],
        required=True, default="livestock")
    group_unit = fields.Char("Group called", help="Flock, herd, litter… used on farm records.", default="Herd")
    weight_max = fields.Float("Usual maximum weight (kg)",
                              help="The app asks the owner to check a heavier weight. Empty: no check.")
    breed_ids = fields.One2many("kach_vet.breed", "species_id")
    breed_count = fields.Integer(compute="_compute_counts")
    animal_count = fields.Integer(compute="_compute_counts")
    farm_count = fields.Integer(compute="_compute_counts")
    active = fields.Boolean(default=True)

    _sql_constraints = [("code_uniq", "unique(code)", "Species code must be unique.")]

    def _compute_counts(self):
        animals = dict(self.env["kach_vet.animal"]._read_group([("species_id", "in", self.ids)], ["species_id"], ["__count"]))
        farms = dict(self.env["kach_vet.farm"]._read_group([("species_id", "in", self.ids)], ["species_id"], ["__count"]))
        for rec in self:
            rec.breed_count = len(rec.breed_ids)
            rec.animal_count = animals.get(rec, 0)
            rec.farm_count = farms.get(rec, 0)


class KachVetBreed(models.Model):
    _name = "kach_vet.breed"
    _description = "Breed"
    _order = "species_id, name"

    name = fields.Char(required=True)
    species_id = fields.Many2one("kach_vet.species", required=True, ondelete="cascade")
    note = fields.Char()
    active = fields.Boolean(default=True)


class KachVetTopic(models.Model):
    _name = "kach_vet.topic"
    _description = "Knowledge topic"
    _order = "sequence, name"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
