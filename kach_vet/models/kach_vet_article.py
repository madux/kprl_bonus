from odoo import _, api, fields, models
from odoo.exceptions import UserError

from . import kach_vet_utils as u
from .kach_vet_product import APPROVER_GROUP

ARTICLE_TYPES = [
    ("article", "Article"), ("disease", "Disease guide"), ("vaccination", "Vaccination guide"), ("faq", "FAQ"),
    ("training", "Training material"), ("bulletin", "Technical bulletin"), ("video", "Video / webinar"),
    ("reference", "Approved reference document"), ("product", "Product technical material"),
]
STATES = [("draft", "Draft"), ("review", "In review"), ("published", "Published"), ("archived", "Archived")]
STATE_COLOUR = {"draft": "grey", "review": "amber", "published": "green", "archived": "grey"}


class KachVetArticle(models.Model):
    _name = "kach_vet.article"
    _description = "Knowledge Centre content"
    _order = "published_on desc, id desc"

    name = fields.Char("Title", required=True)
    article_type = fields.Selection(ARTICLE_TYPES, string="Type", required=True, default="article")
    summary = fields.Text(help="Two or three lines shown in the app list and search results.")
    body = fields.Html()
    species_ids = fields.Many2many("kach_vet.species", "kach_vet_article_species_rel", string="Species")
    topic_ids = fields.Many2many("kach_vet.topic", "kach_vet_article_topic_rel", string="Topics")
    product_ids = fields.Many2many("product.template", "kach_vet_article_product_rel", "article_id", "product_id",
                                   string="Related products", domain="[('kach_vet_is_vet_product', '=', True)]")
    video_url = fields.Char("Video / webinar link")
    attachment_ids = fields.Many2many("ir.attachment", "kach_vet_article_attachment_rel", string="Files")
    image_1920 = fields.Image("Cover image", max_width=1920, max_height=1920)
    state = fields.Selection(STATES, default="draft", required=True, copy=False, index=True)
    author_id = fields.Many2one("res.users", default=lambda self: self.env.user)
    reviewer_id = fields.Many2one("res.users", readonly=True, copy=False)
    published_on = fields.Datetime(readonly=True, copy=False)
    review_note = fields.Text(copy=False)
    view_count = fields.Integer("App views (30 days)", compute="_compute_views")
    preview = fields.Html(compute="_compute_preview", sanitize=False)

    def _compute_views(self):
        since = fields.Datetime.subtract(fields.Datetime.now(), days=30)
        data = dict(self.env["kach_vet.event"]._read_group(
            [("event_type", "=", "article_view"), ("article_id", "in", self.ids), ("create_date", ">=", since)],
            ["article_id"], ["__count"]))
        for rec in self:
            rec.view_count = data.get(rec, 0)

    def write(self, vals):
        if {"body", "summary", "name"} & set(vals) and not self.env.context.get("kach_vet_approving"):
            published = self.filtered(lambda a: a.state == "published")
            if published and not self.env.user.has_group(APPROVER_GROUP):
                raise UserError(_("Published content can only be changed by an approver. Ask one to unpublish it first."))
        return super().write(vals)

    def action_submit(self):
        for rec in self:
            if not rec.species_ids or not rec.topic_ids:
                raise UserError(_("%s: add at least one species and one topic before review.") % rec.name)
        self.write({"state": "review"})

    def action_publish(self):
        if not self.env.user.has_group(APPROVER_GROUP):
            raise UserError(_("Only KPRL technical approvers can publish Knowledge Centre content."))
        self.with_context(kach_vet_approving=True).write({
            "state": "published", "reviewer_id": self.env.user.id, "published_on": fields.Datetime.now(),
            "review_note": False})

    def action_back_to_draft(self):
        if self.filtered(lambda a: a.state == "published") and not self.env.user.has_group(APPROVER_GROUP):
            raise UserError(_("Only approvers can unpublish content."))
        self.write({"state": "draft"})

    def action_archive_content(self):
        self.write({"state": "archived"})

    def action_notify_customers(self):
        """Tell consenting customers who keep these species that new content is out."""
        self.ensure_one()
        if self.state != "published":
            raise UserError(_("Publish the content first."))
        domain = [("kach_vet_consent", "=", True)]
        if self.species_ids:
            domain += ["|", ("kach_vet_animal_ids.species_id", "in", self.species_ids.ids),
                       ("kach_vet_farm_ids.species_id", "in", self.species_ids.ids)]
        partners = self.env["res.partner"].search(domain)
        self.env["kach_vet.notification"].sudo().create([{
            "partner_id": p.id, "title": _("New: %s") % self.name, "body": self.summary or "",
            "notification_type": "content", "res_model": self._name, "res_id": self.id,
        } for p in partners])
        return {"type": "ir.actions.client", "tag": "display_notification",
                "params": {"type": "success", "message": _("%s customers notified.") % len(partners)}}

    @api.depends("name", "article_type", "state", "species_ids", "topic_ids", "product_ids", "summary",
                 "author_id", "reviewer_id", "published_on", "video_url")
    def _compute_preview(self):
        types, states = dict(ARTICLE_TYPES), dict(STATES)
        for rec in self:
            out = u.head(rec.name, u.status(states.get(rec.state), STATE_COLOUR.get(rec.state)), types.get(rec.article_type))
            out += u.tags_row([u.tag(s.name, "rose") for s in rec.species_ids] + [u.tag(t.name, "blue") for t in rec.topic_ids])
            if rec.summary:
                out += u.Markup('<p class="kach_vet_small kach_vet_mt">{}</p>').format(rec.summary)
            out += u.lines([("Related products", ", ".join(rec.product_ids.mapped("name"))),
                            ("Video", rec.video_url), ("Author", rec.author_id.name)])
            out += u.section("Approval")
            s = rec.state
            out += u.timeline([
                ("Drafted", rec.author_id.name, "ok" if s != "draft" else "cur"),
                ("Technical review", "", "ok" if s in ("published", "archived") else "cur" if s == "review" else ""),
                ("Published", (rec.reviewer_id.name or "") + (" · " + fields.Datetime.to_string(rec.published_on)[:10] if rec.published_on else ""),
                 "ok" if s == "published" else ""),
            ])
            rec.preview = out
