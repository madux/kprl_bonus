from odoo import _, api, fields, models
from odoo.exceptions import UserError

from . import kach_vet_utils as u

CATEGORIES = [
    ("antibiotic", "Antibiotics"), ("antiparasitic", "Antiparasitics / dewormers"), ("vitamin", "Vitamins"),
    ("supplement", "Supplements"), ("vaccine", "Vaccines"), ("feed", "Feed-related"),
    ("disinfectant", "Disinfectants / sanitizers"), ("other", "Other animal-health"),
]
APPROVAL = [("draft", "Draft"), ("review", "In review"), ("approved", "Approved"), ("retired", "Retired")]
APPROVAL_COLOUR = {"draft": "grey", "review": "amber", "approved": "green", "retired": "grey"}
# changing any of these on an approved product sends it back to review
MEDICAL_FIELDS = {
    "kach_vet_category", "kach_vet_ingredients", "kach_vet_indications", "kach_vet_species_ids",
    "kach_vet_dosage", "kach_vet_precautions", "kach_vet_contraindications", "kach_vet_withdrawal",
    "kach_vet_storage", "kach_vet_technical_info",
}
APPROVER_GROUP = "kach_vet.group_kach_vet_approver"


class ProductTemplate(models.Model):
    _inherit = "product.template"

    kach_vet_is_vet_product = fields.Boolean("KACH animal-health product", index=True)
    kach_vet_category = fields.Selection(CATEGORIES, string="Product category")
    kach_vet_ingredients = fields.Text("Ingredients / composition")
    kach_vet_indications = fields.Text("Indications / use")
    kach_vet_species_ids = fields.Many2many("kach_vet.species", "kach_vet_product_species_rel",
                                            "product_id", "species_id", string="Target species")
    kach_vet_dosage = fields.Text("Dosage and administration")
    kach_vet_precautions = fields.Text("Precautions")
    kach_vet_contraindications = fields.Text("Contraindications")
    kach_vet_withdrawal = fields.Text("Withdrawal period", help="Meat, egg and milk withdrawal where applicable.")
    kach_vet_storage = fields.Text("Storage")
    kach_vet_technical_info = fields.Html("Approved technical information")
    kach_vet_faq_ids = fields.One2many("kach_vet.product.faq", "product_id", string="FAQs")
    kach_vet_article_ids = fields.Many2many("kach_vet.article", "kach_vet_article_product_rel",
                                            "product_id", "article_id", string="Related knowledge")
    kach_vet_state = fields.Selection(APPROVAL, string="Information status", default="draft", copy=False, index=True)
    kach_vet_submitted_by = fields.Many2one("res.users", "Submitted by", readonly=True, copy=False)
    kach_vet_approved_by = fields.Many2one("res.users", "Approved by", readonly=True, copy=False)
    kach_vet_approved_on = fields.Datetime("Approved on", readonly=True, copy=False)
    kach_vet_review_note = fields.Text("Reviewer note", copy=False)
    kach_vet_view_count = fields.Integer("App views (30 days)", compute="_compute_kach_vet_views")
    kach_vet_preview = fields.Html(compute="_compute_kach_vet_preview", sanitize=False)

    def _compute_kach_vet_views(self):
        since = fields.Datetime.subtract(fields.Datetime.now(), days=30)
        data = dict(self.env["kach_vet.event"]._read_group(
            [("event_type", "=", "product_view"), ("product_id", "in", self.ids), ("create_date", ">=", since)],
            ["product_id"], ["__count"]))
        for rec in self:
            rec.kach_vet_view_count = data.get(rec, 0)

    def write(self, vals):
        if MEDICAL_FIELDS & set(vals) and not self.env.context.get("kach_vet_approving"):
            approved = self.filtered(lambda p: p.kach_vet_state == "approved")
            if approved:
                res = super().write(vals)
                super(ProductTemplate, approved).write({
                    "kach_vet_state": "review", "kach_vet_approved_by": False, "kach_vet_approved_on": False,
                    "kach_vet_review_note": _("Medical information changed after approval; needs a new approval."),
                })
                return res
        return super().write(vals)

    def _kach_vet_check_approver(self):
        if not self.env.user.has_group(APPROVER_GROUP):
            raise UserError(_("Only KPRL technical / regulatory approvers can do this."))

    def action_kach_vet_submit(self):
        for rec in self:
            missing = [label for f, label in (("kach_vet_category", _("category")), ("kach_vet_indications", _("indications")),
                                              ("kach_vet_dosage", _("dosage")), ("kach_vet_species_ids", _("target species")))
                       if not rec[f]]
            if missing:
                raise UserError(_("%s: fill in %s before review.") % (rec.name, ", ".join(missing)))
        self.write({"kach_vet_state": "review", "kach_vet_submitted_by": self.env.user.id})

    def action_kach_vet_approve(self):
        self._kach_vet_check_approver()
        self.with_context(kach_vet_approving=True).write({
            "kach_vet_state": "approved", "kach_vet_approved_by": self.env.user.id,
            "kach_vet_approved_on": fields.Datetime.now(), "kach_vet_review_note": False,
        })

    def action_kach_vet_request_changes(self):
        self._kach_vet_check_approver()
        self.write({"kach_vet_state": "draft"})

    def action_kach_vet_retire(self):
        self._kach_vet_check_approver()
        self.write({"kach_vet_state": "retired"})

    @api.depends("name", "kach_vet_category", "kach_vet_state", "kach_vet_species_ids", "kach_vet_indications",
                 "kach_vet_dosage", "kach_vet_withdrawal", "list_price", "kach_vet_approved_by", "kach_vet_faq_ids",
                 "kach_vet_article_ids")
    def _compute_kach_vet_preview(self):
        cats, states = dict(CATEGORIES), dict(APPROVAL)
        for rec in self:
            out = u.head(rec.name, u.status(states.get(rec.kach_vet_state), APPROVAL_COLOUR.get(rec.kach_vet_state)),
                         cats.get(rec.kach_vet_category, ""))
            out += u.tags_row([u.tag(s.name, "rose") for s in rec.kach_vet_species_ids])
            out += u.lines([
                ("Indications", (rec.kach_vet_indications or "")[:120]),
                ("Dosage", (rec.kach_vet_dosage or "")[:120]),
                ("Withdrawal", (rec.kach_vet_withdrawal or "")[:80]),
                ("FAQs", len(rec.kach_vet_faq_ids)),
                ("Related articles", len(rec.kach_vet_article_ids)),
            ], total=("Price", u.money(rec.list_price, rec.currency_id)))
            out += u.section("Approval")
            s = rec.kach_vet_state
            out += u.timeline([
                ("Drafted", "", "ok" if s != "draft" else "cur"),
                ("Technical review", rec.kach_vet_submitted_by.name or "", "ok" if s in ("approved", "retired") else "cur" if s == "review" else ""),
                ("Approved", (rec.kach_vet_approved_by.name or "") + (" · " + fields.Datetime.to_string(rec.kach_vet_approved_on)[:10] if rec.kach_vet_approved_on else ""),
                 "ok" if s == "approved" else "no" if s == "retired" else ""),
            ])
            if s != "approved":
                out += u.banner("Not visible in the app until a technical / regulatory approver approves it.", "amber")
            rec.kach_vet_preview = out


class KachVetProductFaq(models.Model):
    _name = "kach_vet.product.faq"
    _description = "Product FAQ"
    _order = "sequence, id"

    product_id = fields.Many2one("product.template", required=True, ondelete="cascade")
    sequence = fields.Integer(default=10)
    question = fields.Char(required=True)
    answer = fields.Text(required=True)


class KachVetRecommendationRule(models.Model):
    """Controlled, auditable product recommendations (no AI decides these)."""
    _name = "kach_vet.recommendation.rule"
    _description = "Product recommendation rule"
    _order = "sequence, id"

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    product_id = fields.Many2one("product.template", required=True, ondelete="cascade",
                                 domain="[('kach_vet_is_vet_product', '=', True)]")
    species_ids = fields.Many2many("kach_vet.species", "kach_vet_rule_species_rel", string="Species")
    production_stage = fields.Selection(lambda self: self.env["kach_vet.farm"]._fields["production_stage"].selection,
                                        string="Production stage")
    min_age_days = fields.Integer("From age (days)")
    max_age_days = fields.Integer("To age (days)", help="0 = no upper limit")
    topic_id = fields.Many2one("kach_vet.topic", "Condition / topic")
    rationale = fields.Text(required=True)
    state = fields.Selection([("draft", "Draft"), ("approved", "Approved"), ("retired", "Retired")],
                             default="draft", required=True)
    approved_by = fields.Many2one("res.users", readonly=True)
    approved_on = fields.Datetime(readonly=True)

    def action_approve(self):
        if not self.env.user.has_group(APPROVER_GROUP):
            raise UserError(_("Only KPRL technical / regulatory approvers can approve recommendation rules."))
        self.write({"state": "approved", "approved_by": self.env.user.id, "approved_on": fields.Datetime.now()})

    def action_retire(self):
        self.write({"state": "retired"})

    def action_draft(self):
        self.write({"state": "draft", "approved_by": False, "approved_on": False})

    @api.model
    def _kach_vet_match(self, species, birth_date=None, stage=None):
        rules = self.search([("state", "=", "approved"), ("product_id.kach_vet_state", "=", "approved")])
        age = (fields.Date.today() - birth_date).days if birth_date else None
        out = self.browse()
        for r in rules:
            if r.species_ids and species not in r.species_ids:
                continue
            if r.production_stage and stage and r.production_stage != stage:
                continue
            if age is not None and (age < r.min_age_days or (r.max_age_days and age > r.max_age_days)):
                continue
            out |= r
        return out
