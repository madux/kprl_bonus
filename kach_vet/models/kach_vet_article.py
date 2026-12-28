import math
import re
from datetime import timedelta

from dateutil.relativedelta import relativedelta
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import html2plaintext

from . import kach_vet_utils as u
from .kach_vet_farm import age_label
from .kach_vet_product import APPROVER_GROUP
from .kach_vet_unit import PURPOSES, check_purpose

ARTICLE_TYPES = [
    ("article", "Article"), ("disease", "Disease guide"), ("vaccination", "Vaccination guide"), ("faq", "FAQ"),
    ("training", "Training material"), ("bulletin", "Technical bulletin"), ("video", "Video / webinar"),
    ("reference", "Approved reference document"), ("product", "Product technical material"),
]
STATES = [("draft", "Draft"), ("review", "In review"), ("published", "Published"), ("archived", "Archived")]
STATE_COLOUR = {"draft": "grey", "review": "amber", "published": "green", "archived": "grey"}
# everything a customer reads: editing any of it needs a new approval
CONTENT_FIELDS = {"name", "article_type", "summary", "body", "language", "species_ids", "topic_ids", "product_ids",
                  "image_1920", "attachment_ids", "video_url", "video_size_mb", "video_duration",
                  "min_age_days", "max_age_days", "season_id", "purpose"}
SUMMARY_LENGTH = 240
WORDS_PER_MINUTE = 200
COUNT_IN_DAYS = 70  # a younger flock is known by its day, an older one by weeks or months
BODY_IMAGE = re.compile(r"/web/image/(\d+)(?:-[0-9a-f]+)?")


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
    min_age_days = fields.Integer("From age (days)")
    max_age_days = fields.Integer("To age (days)", help="0 = no upper limit")
    season_id = fields.Many2one("kach_vet.season", "Season", ondelete="restrict", help="Empty: all year.")
    purpose = fields.Selection(PURPOSES, "Who it is for", help="Empty: everyone who keeps these species.")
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
    language = fields.Selection(lambda self: self.env["res.lang"].get_installed(), default=lambda self: self.env.lang or "en_US")
    video_size_mb = fields.Integer("Video size (MB)", help="Shown to customers before they play it.")
    video_duration = fields.Char("Video length", help="For example 12:40.")
    reading_minutes = fields.Integer("Reading time (minutes)", compute="_compute_reading_minutes", store=True)
    version_id = fields.Many2one("kach_vet.article.version", "Version in the app", readonly=True, copy=False)
    version = fields.Integer(related="version_id.version", string="Version number")
    last_editor_id = fields.Many2one("res.users", "Last edited by", readonly=True, copy=False)
    review_due = fields.Date("Next review", readonly=True, copy=False)
    diff = fields.Html("Changes since the app version", compute="_compute_diff", sanitize=False)
    feedback_ids = fields.One2many("kach_vet.article.feedback", "article_id")
    helpful_yes = fields.Integer("Helpful", compute="_compute_helpful")
    helpful_no = fields.Integer("Not helpful", compute="_compute_helpful")

    @api.constrains("summary")
    def _check_summary(self):
        for rec in self:
            if len(rec.summary or "") > SUMMARY_LENGTH:
                raise ValidationError(_("Keep the summary to %s characters.") % SUMMARY_LENGTH)

    @api.constrains("min_age_days", "max_age_days", "season_id", "purpose", "species_ids")
    def _check_audience(self):
        for rec in self:
            if rec.min_age_days < 0 or rec.max_age_days < 0 or 0 < rec.max_age_days < rec.min_age_days:
                raise ValidationError(_("The age range must run from the younger to the older age."))
            if (rec.min_age_days or rec.max_age_days or rec.season_id) and not rec.species_ids:
                raise ValidationError(_("Choose the species this age or season is about."))
            check_purpose(rec.purpose, rec.species_ids)

    @api.depends("body")
    def _compute_reading_minutes(self):
        for rec in self:
            words = len(html2plaintext(rec.body or "").split())
            rec.reading_minutes = max(1, math.ceil(words / WORDS_PER_MINUTE))

    @api.depends("feedback_ids.helpful", "feedback_ids.reason")
    def _compute_helpful(self):
        for rec in self:
            votes = rec.feedback_ids.filtered(lambda f: f.reason != "problem")
            rec.helpful_yes = len(votes.filtered("helpful"))
            rec.helpful_no = len(votes) - rec.helpful_yes

    def _compute_views(self):
        since = fields.Datetime.subtract(fields.Datetime.now(), days=30)
        data = dict(self.env["kach_vet.event"]._read_group(
            [("event_type", "=", "article_view"), ("article_id", "in", self.ids), ("create_date", ">=", since)],
            ["article_id"], ["__count"]))
        for rec in self:
            rec.view_count = data.get(rec, 0)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            vals["last_editor_id"] = self.env.uid
            if vals.get("state") == "published":
                self._kach_vet_check_approver()
        records = super().create(vals_list)
        records.filtered(lambda a: a.state == "published")._kach_vet_publish()
        return records

    def write(self, vals):
        publishing = vals.get("state") == "published"
        if publishing:
            self._kach_vet_check_approver()
            self._kach_vet_check_publishable()
        changed = CONTENT_FIELDS & set(vals) and not self.env.context.get("kach_vet_approving")
        published = self.filtered(lambda a: a.state == "published") if changed else self.browse()
        res = super().write(vals)
        if changed:
            super().write({"last_editor_id": self.env.uid})
        if published:
            super(KachVetArticle, published).write({
                "state": "review", "review_note": _("Changed after publishing; needs a new approval.")})
        if publishing:
            self._kach_vet_publish()
        return res

    def _kach_vet_check_approver(self):
        if not self.env.su and not self.env.user.has_group(APPROVER_GROUP):
            raise UserError(_("Only KPRL technical approvers can publish Knowledge Centre content."))

    def _kach_vet_check_publishable(self):
        for rec in self:
            # four eyes: whoever last changed the content cannot be the one to approve it
            if not self.env.su and rec.last_editor_id == self.env.user:
                raise UserError(_("Someone other than the last editor must approve this."))
            missing = rec.sudo().product_ids.filtered(
                lambda p: not p.kach_vet_version_id or p.kach_vet_state == "retired" or not p.active)
            if missing:
                raise UserError(_("Publish these linked products first: %s") % ", ".join(missing.mapped("name")))

    @api.model
    def _kach_vet_published_domain(self):
        return [("version_id", "!=", False), ("state", "!=", "archived")]

    def _kach_vet_public_body(self):
        """Pictures uploaded in the editor are private; give the published copy public ones."""
        self.ensure_one()
        Attachment, copies = self.env["ir.attachment"].sudo(), {}

        def publish(match):
            found = Attachment.browse(int(match[1])).exists()
            # only this article's own uploads: never expose another record's file
            if not found or found.public or (found.res_model, found.res_id) != (self._name, self.id):
                return match[0]
            if found.id not in copies:
                copies[found.id] = found.copy({"public": True, "res_model": False, "res_id": 0}).id
            return "/web/image/%s" % copies[found.id]

        return Markup(BODY_IMAGE.sub(publish, str(self.body or "")))

    def _kach_vet_publish(self):
        """Freeze the approved article as the version customers see."""
        today = fields.Date.context_today(self)
        for article in self.sudo():
            files = self.env["ir.attachment"].sudo()
            for attachment in article.attachment_ids:
                files |= attachment.copy({"res_model": False, "res_id": 0})
            words = [article.name, article.summary, html2plaintext(article.body or "")] + article.species_ids.mapped(
                "name") + article.topic_ids.mapped("name")
            version = self.env["kach_vet.article.version"].sudo().create({
                "article_id": article.id, "version": (article.version_id.version or 0) + 1,
                "name": article.name, "article_type": article.article_type, "summary": article.summary,
                "body": article._kach_vet_public_body(), "language": article.language,
                "species_ids": [(6, 0, article.species_ids.ids)], "topic_ids": [(6, 0, article.topic_ids.ids)],
                "product_ids": [(6, 0, article.product_ids.ids)], "image": article.image_1920,
                "min_age_days": article.min_age_days, "max_age_days": article.max_age_days, "season_id": article.season_id.id,
                "purpose": article.purpose,
                "file_ids": [(6, 0, files.ids)], "video_url": article.video_url,
                "video_size_mb": article.video_size_mb, "video_duration": article.video_duration,
                "reading_minutes": article.reading_minutes, "search_text": " ".join(w for w in words if w).lower(),
                "approved_by": article.reviewer_id.id or self.env.uid,
                "approved_on": article.published_on or fields.Datetime.now(),
            })
            super(KachVetArticle, article).write({"version_id": version.id, "review_due": today + relativedelta(years=1)})

    def _kach_vet_values(self, source):
        """Readable content of the draft (self) or of its published version, for comparison."""
        names = lambda records: ", ".join(sorted(records.mapped("name")))
        age = ""
        if source.min_age_days or source.max_age_days:
            age = _("day %s to %s") % (source.min_age_days, source.max_age_days) if source.max_age_days else _("from day %s") % source.min_age_days
        return {
            _("Title"): source.name, _("Type"): dict(ARTICLE_TYPES).get(source.article_type), _("Summary"): source.summary,
            _("Body"): html2plaintext(source.body or "").strip(), _("Species"): names(source.species_ids),
            _("Topics"): names(source.topic_ids), _("Related products"): names(source.product_ids),
            _("Video"): source.video_url, _("Age"): age, _("Season"): source.season_id.name,
            _("Who it is for"): dict(PURPOSES).get(source.purpose),
        }

    # ---- choosing for a customer's own animals: only facts about the animals, never what the person read ----

    @api.model
    def _kach_vet_subjects(self, units, animals, species):
        """(species, age in days or None, name or None, age in words, purpose or None) for each flock and animal,
        and each species kept without one."""
        today, out = fields.Date.context_today(self), []
        for unit in units:
            age = unit._kach_vet_age_days()
            text = "" if age is None else _("day %s") % age if age < COUNT_IN_DAYS else age_label(today - timedelta(days=age), today)
            out.append((unit.species_id, age, unit.name, text, unit.purpose))
        for animal in animals:
            out.append((animal.species_id, animal._kach_vet_age_days(), animal.name, animal.age_label or "", None))
        return out + [(one, None, None, "", None) for one in species - units.species_id - animals.species_id]

    def _kach_vet_fit(self, subject, today):
        """Why the approved version suits this subject, True when it may (age or purpose not known), False when it does not."""
        version = self.version_id
        species, age, name, age_text, purpose = subject
        if species not in version.species_ids or (version.purpose and purpose and purpose != version.purpose):
            return False
        if version.season_id and not version.season_id._kach_vet_in_force(today):
            return False
        aged = version.min_age_days or version.max_age_days
        if aged and age is not None and (age < version.min_age_days or (version.max_age_days and age > version.max_age_days)):
            return False
        if not name or not (aged or version.season_id or version.purpose) or (aged and age is None) or (version.purpose and not purpose):
            return True
        parts = [name] + ([age_text] if aged else []) + ([version.season_id.name.lower()] if version.season_id else [])
        if len(parts) == 1:
            parts.append(dict(PURPOSES)[version.purpose].lower())
        return _("For %s") % ", ".join(parts)

    @api.model
    def _kach_vet_for_subjects(self, subjects):
        """(picks, rest): picks are [(article, reason)], taking the subjects in turn so one flock does not fill the
        list; rest are articles about these species with nothing against them. Newest first."""
        today = fields.Date.context_today(self)
        species = self.env["kach_vet.species"].union(*[s[0] for s in subjects])
        found = self.search(self._kach_vet_published_domain() + [("version_id.species_ids", "in", species.ids)])
        found = found.sorted(lambda a: (a.version_id.approved_on, a.id), reverse=True)
        lists, rest = [[] for _subject in subjects], self.browse()
        for article in found:
            fits = [article._kach_vet_fit(subject, today) for subject in subjects]
            for own, fit in zip(lists, fits):
                if isinstance(fit, str):
                    own.append((article, fit))
            if any(fit is True for fit in fits):
                rest |= article
        picks, seen = [], self.browse()
        while any(lists):
            for own in lists:
                while own:
                    article, reason = own.pop(0)
                    if article not in seen:
                        seen |= article
                        picks.append((article, reason))
                        break
        return picks, rest - seen

    @api.depends("version_id", *CONTENT_FIELDS)
    def _compute_diff(self):
        for rec in self:
            rec.diff = False
            if not rec.version_id:
                continue
            old, new = rec._kach_vet_values(rec.version_id), rec._kach_vet_values(rec)
            rows = Markup("").join(
                Markup("<tr><th>%s</th><td>%s</td><td>%s</td></tr>") % (label, (old[label] or "")[:1500], (value or "")[:1500])
                for label, value in new.items() if (value or "") != (old[label] or ""))
            if rows:
                rec.diff = Markup('<table class="table table-sm"><tr><th/><th>In the app now</th><th>Your changes</th></tr>%s</table>') % rows

    def action_submit(self):
        for rec in self:
            if not rec.topic_ids:
                raise UserError(_("%s: add at least one topic before review.") % rec.name)
        self.write({"state": "review"})

    def action_publish(self):
        self._kach_vet_check_approver()
        self.with_context(kach_vet_approving=True).write({
            "state": "published", "reviewer_id": self.env.user.id, "published_on": fields.Datetime.now(),
            "review_note": False})

    def action_back_to_draft(self):
        if self.filtered(lambda a: a.state == "published"):
            raise UserError(_("Use Unpublish for published content."))
        self.write({"state": "draft"})

    def action_unpublish(self):
        """Take it out of the app; the draft stays."""
        self._kach_vet_check_approver()
        self.write({"state": "draft", "version_id": False, "review_due": False})

    def action_archive_content(self):
        if self.filtered("version_id"):
            self._kach_vet_check_approver()
        self.write({"state": "archived"})

    def action_notify_customers(self):
        """Tell consenting customers who keep these species that new content is out."""
        self.ensure_one()
        if not self.version_id or self.state == "archived":
            raise UserError(_("Publish the content first."))
        domain = [("kach_vet_consent", "=", True)]
        if self.species_ids:
            domain += ["|", ("kach_vet_animal_ids.species_id", "in", self.species_ids.ids),
                       ("kach_vet_farm_ids.species_id", "in", self.species_ids.ids)]
        partners = self.env["res.partner"].search(domain)
        partners._kach_vet_notify(_("New: %s") % self.name, self.summary or "", self, "content")
        return {"type": "ir.actions.client", "tag": "display_notification",
                "params": {"type": "success", "message": _("%s customers notified.") % len(partners)}}

    @api.depends("name", "article_type", "state", "species_ids", "topic_ids", "product_ids", "summary",
                 "author_id", "reviewer_id", "published_on", "video_url")
    def _compute_preview(self):
        types, states = dict(ARTICLE_TYPES), dict(STATES)
        for rec in self:
            out = u.head(rec.name, u.status(states.get(rec.state), STATE_COLOUR.get(rec.state)), types.get(rec.article_type))
            out += u.tags_row([u.tag(s.name, "blue") for s in rec.species_ids] + [u.tag(t.name, "blue") for t in rec.topic_ids])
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
