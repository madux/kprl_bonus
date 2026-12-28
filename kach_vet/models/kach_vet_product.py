from dateutil.relativedelta import relativedelta

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from . import kach_vet_utils as u
from .kach_vet_catalog import FORMS

CATEGORIES = [
    ("antibiotic", "Antibiotics"), ("antiparasitic", "Antiparasitics / dewormers"), ("vitamin", "Vitamins"),
    ("supplement", "Supplements"), ("vaccine", "Vaccines"), ("feed", "Feed-related"),
    ("disinfectant", "Disinfectants / sanitizers"), ("other", "Other animal-health"),
]
APPROVAL = [("draft", "Draft"), ("review", "In review"), ("approved", "Approved"), ("retired", "Withdrawn")]
APPROVAL_COLOUR = {"draft": "grey", "review": "amber", "approved": "green", "retired": "grey"}
# changing any of these on an approved product sends it back to review
MEDICAL_FIELDS = {
    "kach_vet_category", "kach_vet_ingredients", "kach_vet_indications", "kach_vet_species_ids",
    "kach_vet_dosage", "kach_vet_precautions", "kach_vet_contraindications", "kach_vet_withdrawal",
    "kach_vet_storage", "kach_vet_technical_info",
    "kach_vet_withdrawal_meat_days", "kach_vet_withdrawal_milk_days", "kach_vet_withdrawal_egg_days",
}
APPROVER_GROUP = "kach_vet.group_kach_vet_approver"
# everything a customer reads: editing any of it needs a new approval
CONTENT_FIELDS = MEDICAL_FIELDS | {
    "name", "image_1920", "kach_vet_form", "kach_vet_pack_sizes", "kach_vet_nafdac", "kach_vet_requires_vet",
    "kach_vet_leaflet", "kach_vet_gallery_ids", "kach_vet_dose_ids", "kach_vet_faq_ids",
}
# the snapshot keeps these as they were approved
SNAPSHOT_TEXT = ["kach_vet_ingredients", "kach_vet_indications", "kach_vet_dosage", "kach_vet_precautions",
                 "kach_vet_contraindications", "kach_vet_withdrawal", "kach_vet_storage", "kach_vet_pack_sizes",
                 "kach_vet_nafdac", "kach_vet_requires_vet", "kach_vet_withdrawal_meat_days",
                 "kach_vet_withdrawal_milk_days", "kach_vet_withdrawal_egg_days"]
WITHDRAWN_DAYS = 90


def _readable(value):
    if isinstance(value, list):
        return "; ".join(" ".join(str(v) for v in row.values() if v) for row in value)
    return "" if value in (None, False) else str(value)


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
    kach_vet_withdrawal_meat_days = fields.Integer("Meat withdrawal (days)", help="0: not recorded; the app says to check the label.")
    kach_vet_withdrawal_milk_days = fields.Integer("Milk withdrawal (days)")
    kach_vet_withdrawal_egg_days = fields.Integer("Egg withdrawal (days)")
    kach_vet_technical_info = fields.Html("Approved technical information")
    kach_vet_faq_ids = fields.One2many("kach_vet.product.faq", "product_id", string="FAQs")
    kach_vet_article_ids = fields.Many2many("kach_vet.article", "kach_vet_article_product_rel",
                                            "product_id", "article_id", string="Related knowledge")
    kach_vet_state = fields.Selection(APPROVAL, string="Information status", default="draft", copy=False, index=True)
    kach_vet_submitted_by = fields.Many2one("res.users", "Submitted by", readonly=True, copy=False)
    kach_vet_approved_by = fields.Many2one("res.users", "Approved by", readonly=True, copy=False)
    kach_vet_approved_on = fields.Datetime("Approved on", readonly=True, copy=False)
    kach_vet_review_note = fields.Text("Reviewer note", copy=False)
    kach_vet_form = fields.Selection(FORMS, "Form")
    kach_vet_pack_sizes = fields.Char("Pack sizes")
    kach_vet_nafdac = fields.Char("NAFDAC Reg. No.")
    kach_vet_requires_vet = fields.Boolean("Prescription only")
    kach_vet_leaflet = fields.Binary("Leaflet (PDF)", attachment=True)
    kach_vet_leaflet_name = fields.Char()
    kach_vet_gallery_ids = fields.Many2many("ir.attachment", "kach_vet_product_gallery_rel", "product_id",
                                            "attachment_id", string="More photos")
    kach_vet_dose_ids = fields.One2many("kach_vet.product.dose", "product_id", string="Dosage by species", copy=True)
    kach_vet_version_id = fields.Many2one("kach_vet.product.version", "Version in the app", readonly=True, copy=False)
    kach_vet_version = fields.Integer(related="kach_vet_version_id.version", string="Version number")
    kach_vet_last_editor_id = fields.Many2one("res.users", "Last edited by", readonly=True, copy=False)
    kach_vet_review_due = fields.Date("Next review", readonly=True, copy=False)
    kach_vet_withdrawn_on = fields.Date("Withdrawn on", readonly=True, copy=False)
    kach_vet_diff = fields.Html("Changes since the app version", compute="_compute_kach_vet_diff", sanitize=False)
    kach_vet_view_count = fields.Integer("App views (30 days)", compute="_compute_kach_vet_views")
    kach_vet_preview = fields.Html(compute="_compute_kach_vet_preview", sanitize=False)

    def _compute_kach_vet_views(self):
        since = fields.Datetime.subtract(fields.Datetime.now(), days=30)
        data = dict(self.env["kach_vet.event"]._read_group(
            [("event_type", "=", "product_view"), ("product_id", "in", self.ids), ("create_date", ">=", since)],
            ["product_id"], ["__count"]))
        for rec in self:
            rec.kach_vet_view_count = data.get(rec, 0)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("kach_vet_is_vet_product"):
                vals["kach_vet_last_editor_id"] = self.env.uid
                if vals.get("kach_vet_state") == "approved":
                    self._kach_vet_check_approver()
        records = super().create(vals_list)
        records.filtered(lambda p: p.kach_vet_is_vet_product and p.kach_vet_state == "approved")._kach_vet_publish()
        return records

    def write(self, vals):
        approving = vals.get("kach_vet_state") == "approved"
        if approving:
            self._kach_vet_check_approver()
            # four eyes: whoever last changed the content cannot be the one to approve it
            if not self.env.su and self.filtered(lambda p: p.kach_vet_last_editor_id == self.env.user):
                raise UserError(_("Someone other than the last editor must approve this."))
        changed = CONTENT_FIELDS & set(vals) and not self.env.context.get("kach_vet_approving")
        approved = self.browse()
        if changed:
            approved = self.filtered(lambda p: p.kach_vet_state == "approved")
        res = super().write(vals)
        if changed:
            super(ProductTemplate, self.filtered("kach_vet_is_vet_product")).write({"kach_vet_last_editor_id": self.env.uid})
        if approved:
            super(ProductTemplate, approved).write({
                "kach_vet_state": "review", "kach_vet_approved_by": False, "kach_vet_approved_on": False,
                "kach_vet_review_note": _("Product information changed after approval; needs a new approval."),
            })
        if approving:
            self.filtered("kach_vet_is_vet_product")._kach_vet_publish()
        return res

    # ------------------------------------------------------------------ publishing
    def _kach_vet_snapshot(self):
        self.ensure_one()
        data = {name[len("kach_vet_"):]: self[name] or None for name in SNAPSHOT_TEXT}
        data["doses"] = [{"species": d.species_id.name, "dose": d.dose, "route": d.route or None, "duration": d.duration or None}
                         for d in self.kach_vet_dose_ids]
        data["faqs"] = [{"question": f.question, "answer": f.answer} for f in self.kach_vet_faq_ids]
        return data

    def _kach_vet_publish(self):
        """Freeze the approved information as the version customers see."""
        today = fields.Date.context_today(self)
        for product in self.sudo():
            categories = dict(CATEGORIES)
            words = [product.name, product.default_code, product.kach_vet_ingredients, product.kach_vet_indications,
                     categories.get(product.kach_vet_category)] + product.kach_vet_species_ids.mapped("name")
            gallery = self.env["ir.attachment"].sudo()
            for attachment in product.kach_vet_gallery_ids:
                gallery |= attachment.copy({"res_model": False, "res_id": 0})
            version = self.env["kach_vet.product.version"].sudo().create({
                "product_id": product.id, "version": (product.kach_vet_version_id.version or 0) + 1,
                "name": product.name, "category": product.kach_vet_category, "form": product.kach_vet_form,
                "species_ids": [(6, 0, product.kach_vet_species_ids.ids)], "data": product._kach_vet_snapshot(),
                "search_text": " ".join(w for w in words if w).lower(), "image": product.image_1024,
                "leaflet": product.kach_vet_leaflet, "leaflet_name": product.kach_vet_leaflet_name,
                "gallery_ids": [(6, 0, gallery.ids)],
                "approved_by": product.kach_vet_approved_by.id or self.env.uid,
                "approved_on": product.kach_vet_approved_on or fields.Datetime.now(),
            })
            super(ProductTemplate, product).write({
                "kach_vet_version_id": version.id, "kach_vet_review_due": today + relativedelta(years=1),
                "kach_vet_withdrawn_on": False,
            })

    @api.model
    def _kach_vet_published_domain(self):
        return [("kach_vet_is_vet_product", "=", True), ("kach_vet_version_id", "!=", False),
                ("kach_vet_state", "!=", "retired"), ("active", "=", True)]

    @api.depends("kach_vet_version_id", "name", "kach_vet_indications", "kach_vet_dosage", "kach_vet_ingredients",
                 "kach_vet_precautions", "kach_vet_contraindications", "kach_vet_withdrawal", "kach_vet_storage",
                 "kach_vet_withdrawal_meat_days", "kach_vet_withdrawal_milk_days", "kach_vet_withdrawal_egg_days",
                 "kach_vet_nafdac", "kach_vet_pack_sizes", "kach_vet_dose_ids", "kach_vet_faq_ids")
    def _compute_kach_vet_diff(self):
        for rec in self:
            old = rec.kach_vet_version_id.data if rec.kach_vet_version_id else None
            if not old:
                rec.kach_vet_diff = False
                continue
            new = rec._kach_vet_snapshot()
            new["name"], old = rec.name, dict(old, name=rec.kach_vet_version_id.name)
            rows = [(rec._fields.get("kach_vet_" + key, rec._fields.get(key)), key) for key in new if (new[key] or None) != (old.get(key) or None)]
            body = Markup("").join(
                Markup("<tr><th>%s</th><td>%s</td><td>%s</td></tr>") % (
                    field.string if field else {"doses": "Dosage by species", "faqs": "FAQs"}.get(key, key),
                    _readable(old.get(key)), _readable(new[key]))
                for field, key in rows)
            rec.kach_vet_diff = Markup('<table class="table table-sm"><tr><th/><th>In the app now</th><th>Your changes</th></tr>%s</table>') % body if rows else False

    def _kach_vet_check_approver(self):
        if not self.env.su and not self.env.user.has_group(APPROVER_GROUP):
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
        self.write({"kach_vet_state": "retired", "kach_vet_withdrawn_on": fields.Date.context_today(self)})

    def action_kach_vet_reopen(self):
        self._kach_vet_check_approver()
        self.write({"kach_vet_state": "draft"})

    def action_kach_vet_tell_users(self):
        """Withdrawn or relabelled: tell people who recorded using it in the last 90 days."""
        self._kach_vet_check_approver()
        self.ensure_one()
        since = fields.Date.context_today(self) - relativedelta(days=WITHDRAWN_DAYS)
        partners = self.env["kach_vet.health.record"].sudo().search(
            [("product_id", "=", self.id), ("date", ">=", since)]).mapped("partner_id")
        partners._kach_vet_notify(_("Notice about %s") % self.name,
                                  _("KPRL has withdrawn or updated this product. Check with a vet before using it again."))
        return {"type": "ir.actions.client", "tag": "display_notification",
                "params": {"type": "success", "message": _("%s customers told.") % len(partners)}}

    @api.depends("name", "kach_vet_category", "kach_vet_state", "kach_vet_species_ids", "kach_vet_indications",
                 "kach_vet_dosage", "kach_vet_withdrawal", "list_price", "kach_vet_approved_by", "kach_vet_faq_ids",
                 "kach_vet_article_ids")
    def _compute_kach_vet_preview(self):
        cats, states = dict(CATEGORIES), dict(APPROVAL)
        for rec in self:
            out = u.head(rec.name, u.status(states.get(rec.kach_vet_state), APPROVAL_COLOUR.get(rec.kach_vet_state)),
                         cats.get(rec.kach_vet_category, ""))
            out += u.tags_row([u.tag(s.name, "blue") for s in rec.kach_vet_species_ids])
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
    production_stage = fields.Selection(lambda self: self.env["kach_vet.unit"]._stages(),
                                        string="Production stage")
    min_age_days = fields.Integer("From age (days)")
    max_age_days = fields.Integer("To age (days)", help="0 = no upper limit")
    topic_id = fields.Many2one("kach_vet.topic", "Condition / topic")
    season_id = fields.Many2one("kach_vet.season", "Season", help="Empty: all year.")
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
        rules = self.search([("state", "=", "approved"), ("product_id.kach_vet_version_id", "!=", False),
                             ("product_id.kach_vet_state", "!=", "retired")])
        age = (fields.Date.context_today(self) - birth_date).days if birth_date else None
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
