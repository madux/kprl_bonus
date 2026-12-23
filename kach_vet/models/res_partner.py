from odoo import api, fields, models

from . import kach_vet_utils as u

CUSTOMER_TYPES = [
    ("farmer", "Farmer / farm owner"),
    ("pet_owner", "Pet owner"),
    ("vet", "Veterinarian / professional"),
    ("distributor", "Distributor"),
    ("customer", "KPRL customer"),
]
TYPE_COLOUR = {"farmer": "green", "pet_owner": "violet", "vet": "blue", "distributor": "amber", "customer": "teal"}


class ResPartner(models.Model):
    _inherit = "res.partner"

    kach_vet_type = fields.Selection(CUSTOMER_TYPES, string="VetCare customer type", index=True)
    kach_vet_consent = fields.Boolean("Data protection accepted", copy=False)
    kach_vet_consent_date = fields.Datetime("Accepted on", copy=False, readonly=True)
    kach_vet_source = fields.Selection(
        [("app", "Mobile app"), ("backoffice", "Back office"), ("sales", "Sales rep"), ("event", "Event / training")],
        string="Registered through", default="backoffice")
    kach_vet_rep_id = fields.Many2one("hr.employee", string="Sales / technical rep")
    kach_vet_animal_ids = fields.One2many("kach_vet.animal", "partner_id", string="Animals")
    kach_vet_farm_ids = fields.One2many("kach_vet.farm", "partner_id", string="Farms")
    kach_vet_consultation_ids = fields.One2many("kach_vet.consultation", "partner_id", string="Consultations")
    kach_vet_animal_count = fields.Integer(compute="_compute_kach_vet_counts", string="Animal count")
    kach_vet_farm_count = fields.Integer(compute="_compute_kach_vet_counts", string="Farm count")
    kach_vet_consultation_count = fields.Integer(compute="_compute_kach_vet_counts", string="Consultation count")
    kach_vet_preview = fields.Html(compute="_compute_kach_vet_preview", sanitize=False)

    @api.depends("kach_vet_animal_ids", "kach_vet_farm_ids", "kach_vet_consultation_ids")
    def _compute_kach_vet_counts(self):
        for rec in self:
            rec.kach_vet_animal_count = len(rec.kach_vet_animal_ids)
            rec.kach_vet_farm_count = len(rec.kach_vet_farm_ids)
            rec.kach_vet_consultation_count = len(rec.kach_vet_consultation_ids)

    @api.onchange("kach_vet_consent")
    def _onchange_kach_vet_consent(self):
        self.kach_vet_consent_date = fields.Datetime.now() if self.kach_vet_consent else False

    def write(self, vals):
        if vals.get("kach_vet_consent") and "kach_vet_consent_date" not in vals:
            vals["kach_vet_consent_date"] = fields.Datetime.now()
        return super().write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("kach_vet_consent") and not vals.get("kach_vet_consent_date"):
                vals["kach_vet_consent_date"] = fields.Datetime.now()
        return super().create(vals_list)

    @api.depends("name", "kach_vet_type", "kach_vet_consent", "city", "state_id", "phone", "email",
                 "kach_vet_animal_ids", "kach_vet_farm_ids", "kach_vet_consultation_ids.state")
    def _compute_kach_vet_preview(self):
        labels = dict(CUSTOMER_TYPES)
        for rec in self:
            open_cases = rec.kach_vet_consultation_ids.filtered(lambda c: c.state not in ("done", "cancelled"))
            place = ", ".join(p for p in (rec.city, rec.state_id.name) if p)
            out = u.head(rec.name, u.tag(labels.get(rec.kach_vet_type), TYPE_COLOUR.get(rec.kach_vet_type, "")), place)
            out += u.lines([
                ("Phone", rec.phone or rec.mobile),
                ("Email", rec.email),
                ("Animals", len(rec.kach_vet_animal_ids)),
                ("Farms", len(rec.kach_vet_farm_ids)),
                ("Open consultations", len(open_cases)),
            ])
            if not rec.kach_vet_consent:
                out += u.banner("Data protection agreement not yet accepted. The app must collect it before any data is used.", "red")
            out += u.section("Farms")
            out += u.bullets(["%s · %s %s" % (f.name, f.headcount_current, f.species_id.name or "") for f in rec.kach_vet_farm_ids[:6]],
                             "No farm registered")
            out += u.section("Animals")
            out += u.bullets(["%s · %s" % (a.name, a.species_id.name or "") for a in rec.kach_vet_animal_ids[:6]],
                             "No animal registered")
            rec.kach_vet_preview = out

    def action_kach_vet_open(self, model, name):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window", "name": name, "res_model": model,
            "view_mode": "tree,form", "domain": [("partner_id", "=", self.id)],
            "context": {"default_partner_id": self.id},
        }

    def action_kach_vet_animals(self):
        return self.action_kach_vet_open("kach_vet.animal", "Animals")

    def action_kach_vet_farms(self):
        return self.action_kach_vet_open("kach_vet.farm", "Farms")

    def action_kach_vet_consultations(self):
        return self.action_kach_vet_open("kach_vet.consultation", "Consultations")
