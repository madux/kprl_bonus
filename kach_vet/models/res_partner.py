from odoo import api, fields, models
from odoo.tools.misc import hash_sign, verify_hash_signed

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

    kach_vet_type = fields.Selection(CUSTOMER_TYPES, string="KachCare customer type", index=True)
    kach_vet_consent = fields.Boolean("Data protection accepted", copy=False)
    kach_vet_vet_suspended = fields.Boolean("Ask a Vet suspended", help="Use after repeated abuse.")
    kach_vet_consent_date = fields.Datetime("Accepted on", copy=False, readonly=True)
    kach_vet_source = fields.Selection(
        [("app", "Mobile app"), ("backoffice", "Back office"), ("sales", "Sales rep"), ("event", "Event / training")],
        string="Registered through", default="backoffice")
    kach_vet_phone = fields.Char("App phone number", index=True, copy=False, help="E.164, used for SMS sign-in.")
    kach_vet_keeps_pets = fields.Boolean("Keeps pets")
    kach_vet_has_farm = fields.Boolean("Has a farm")
    # the address that was confirmed, so that changing the email asks again
    kach_vet_email_confirmed = fields.Char("Confirmed email address", readonly=True, copy=False)
    kach_vet_email_verified = fields.Boolean("Email confirmed", compute="_compute_kach_vet_email_verified")

    @api.depends("email_normalized", "kach_vet_email_confirmed")
    def _compute_kach_vet_email_verified(self):
        for partner in self:
            partner.kach_vet_email_verified = bool(partner.email_normalized) \
                and partner.email_normalized == partner.kach_vet_email_confirmed

    def _kach_vet_send_verification(self):
        """Queue the confirmation email; the link is signed and lasts 48 hours."""
        self.ensure_one()
        token = hash_sign(self.sudo().env, "kach_vet-verify-email", [self.id, self.email_normalized], expiration_hours=48)
        url = "%s/app/verify-email?token=%s" % (self.get_base_url(), token)
        template = self.env.ref("kach_vet.mail_verify_email").sudo()
        template.with_context(kach_vet_url=url).send_mail(self.id)

    @api.model
    def _kach_vet_confirm_email(self, token):
        """The partner whose address the link confirms, or an empty set."""
        try:
            values = verify_hash_signed(self.sudo().env, "kach_vet-verify-email", token)
        except ValueError:
            values = None
        partner = self.sudo().browse(values[0]).exists() if values else self.browse()
        if not partner or partner.email_normalized != values[1]:
            return self.browse()
        partner.kach_vet_email_confirmed = values[1]
        return partner
    # follows the latest marketing consent; sales reps and broadcasts only reach these customers
    kach_vet_contact_ok = fields.Boolean("Agreed to be contacted", copy=False, index=True)
    kach_vet_species_search = fields.Many2one("kach_vet.species", "Species kept", store=False,
                                              compute="_compute_kach_vet_species_search", search="_search_kach_vet_species")
    kach_vet_consent_ids = fields.One2many("kach_vet.consent", "partner_id", string="Consent history",
                                           groups="kach_vet.group_kach_vet_manager")
    kach_vet_device_ids = fields.Many2many("kach_vet.device", compute="_compute_kach_vet_devices", string="Devices",
                                           groups="kach_vet.group_kach_vet_manager")
    kach_vet_listed = fields.Boolean("Show in the app under Where to buy", help="Name, phone and address become public.")
    kach_vet_species_ids = fields.Many2many("kach_vet.species", "kach_vet_partner_species_rel", string="Animals kept")
    kach_vet_onboarding_step = fields.Integer("Setup steps done", default=0, copy=False)
    kach_vet_rep_id = fields.Many2one("hr.employee", string="Sales / technical rep")
    kach_vet_animal_ids = fields.One2many("kach_vet.animal", "partner_id", string="Animals")
    kach_vet_farm_ids = fields.One2many("kach_vet.farm", "partner_id", string="Farms")
    kach_vet_consultation_ids = fields.One2many("kach_vet.consultation", "partner_id", string="Consultations")
    kach_vet_animal_count = fields.Integer(compute="_compute_kach_vet_counts", string="Animal count")
    kach_vet_farm_count = fields.Integer(compute="_compute_kach_vet_counts", string="Farm count")
    kach_vet_consultation_count = fields.Integer(compute="_compute_kach_vet_counts", string="Consultation count")
    kach_vet_preview = fields.Html(compute="_compute_kach_vet_preview", sanitize=False)

    def _compute_kach_vet_species_search(self):
        self.kach_vet_species_search = False

    def _search_kach_vet_species(self, operator, value):
        if isinstance(value, str):
            ids = self.env["kach_vet.species"].search([("name", operator, value)]).ids
        else:
            ids = value if isinstance(value, list) else [value]
        return ["|", "|", ("kach_vet_species_ids", "in", ids), ("kach_vet_animal_ids.species_id", "in", ids),
                ("kach_vet_farm_ids.unit_ids.species_id", "in", ids)]

    @api.depends("user_ids")
    def _compute_kach_vet_devices(self):
        for partner in self:
            partner.kach_vet_device_ids = self.env["kach_vet.device"].search(
                [("user_id", "in", partner.user_ids.ids), ("revoked", "=", False)])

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
            open_cases = rec.kach_vet_consultation_ids.filtered(lambda c: c.state not in ("draft", "resolved", "closed", "cancelled"))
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
