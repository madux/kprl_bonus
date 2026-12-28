"""What customers see: the last approved version of a product, never the draft being edited."""
import logging

import psycopg2

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

FORMS = [("powder", "Powder"), ("liquid", "Liquid"), ("injectable", "Injectable"), ("tablet", "Tablet"), ("spray", "Spray")]


class KachVetProductDose(models.Model):
    _name = "kach_vet.product.dose"
    _description = "Dosage line, copied from the approved label"
    _order = "sequence, id"

    product_id = fields.Many2one("product.template", required=True, ondelete="cascade")
    sequence = fields.Integer(default=10)
    species_id = fields.Many2one("kach_vet.species", required=True)
    dose = fields.Char(required=True)
    route = fields.Char()
    duration = fields.Char()


class KachVetProductVersion(models.Model):
    _name = "kach_vet.product.version"
    _description = "Approved product version"
    _order = "product_id, version desc"

    product_id = fields.Many2one("product.template", required=True, ondelete="cascade", index=True)
    version = fields.Integer(required=True)
    name = fields.Char(required=True)
    category = fields.Char()
    form = fields.Char()
    species_ids = fields.Many2many("kach_vet.species", "kach_vet_version_species_rel", "version_id", "species_id")
    data = fields.Json()
    search_text = fields.Text()
    image = fields.Binary(attachment=True)
    leaflet = fields.Binary(attachment=True)
    leaflet_name = fields.Char()
    gallery_ids = fields.Many2many("ir.attachment", "kach_vet_version_gallery_rel", "version_id", "attachment_id")
    approved_by = fields.Many2one("res.users", readonly=True)
    approved_on = fields.Datetime(readonly=True)

    def init(self):
        """Typo-tolerant search uses pg_trgm; without it, search still matches exact fragments."""
        try:
            with self.env.cr.savepoint():
                self.env.cr.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        except psycopg2.Error:
            _logger.warning("KachCare: pg_trgm is not available, product search will not correct typing mistakes")

    @api.model
    def _kach_vet_search_ids(self, term):
        """Ids of current, visible versions matching `term`, best first."""
        self.flush_model()
        self.env["product.template"].flush_model(["kach_vet_version_id", "kach_vet_state", "active"])
        return _ranked_ids(self.env, "kach_vet_product_version v JOIN product_template p ON p.kach_vet_version_id = v.id",
                           "p.active AND p.kach_vet_state != 'retired'", term)


def _ranked_ids(env, tables, visible, term):
    """Ids of `v` rows whose search_text matches `term` or a synonym. `tables`, `visible`: fixed SQL."""
    env.cr.execute("SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm'")
    fuzzy = bool(env.cr.fetchone())
    terms = [term] + env["kach_vet.synonym"]._kach_vet_expand(term)
    score = "greatest(%s)" % ", ".join(["word_similarity(%s, v.search_text)"] * len(terms)) if fuzzy else "0"
    match = " OR ".join(["v.search_text LIKE %s"] * len(terms) + (["word_similarity(%s, v.search_text) >= 0.35"] * len(terms) if fuzzy else []))
    like = ["%%%s%%" % t.replace("\\", "").replace("%", "").replace("_", " ") for t in terms]
    env.cr.execute("""
        SELECT v.id FROM %s
         WHERE %s AND (%s)
         ORDER BY (v.search_text LIKE %%s) DESC, %s DESC, v.name""" % (tables, visible, match, score),
        like + (terms if fuzzy else []) + [like[0]] + (terms if fuzzy else []))
    return [row[0] for row in env.cr.fetchall()]


class KachVetArticleVersion(models.Model):
    _name = "kach_vet.article.version"
    _description = "Approved article version"
    _order = "article_id, version desc"

    article_id = fields.Many2one("kach_vet.article", required=True, ondelete="cascade", index=True)
    version = fields.Integer(required=True)
    name = fields.Char(required=True)
    article_type = fields.Char()
    summary = fields.Text()
    body = fields.Html()
    language = fields.Char()
    species_ids = fields.Many2many("kach_vet.species", "kach_vet_artver_species_rel", "version_id", "species_id")
    topic_ids = fields.Many2many("kach_vet.topic", "kach_vet_artver_topic_rel", "version_id", "topic_id")
    product_ids = fields.Many2many("product.template", "kach_vet_artver_product_rel", "version_id", "product_id")
    min_age_days = fields.Integer()
    max_age_days = fields.Integer()
    season_id = fields.Many2one("kach_vet.season", ondelete="restrict")
    purpose = fields.Char()
    image = fields.Binary(attachment=True)
    file_ids = fields.Many2many("ir.attachment", "kach_vet_artver_file_rel", "version_id", "attachment_id")
    video_url = fields.Char()
    video_size_mb = fields.Integer()
    video_duration = fields.Char()
    reading_minutes = fields.Integer()
    search_text = fields.Text()
    approved_by = fields.Many2one("res.users", readonly=True)
    approved_on = fields.Datetime(readonly=True, index=True)

    @api.model
    def _kach_vet_search_ids(self, term):
        self.flush_model()
        self.env["kach_vet.article"].flush_model(["version_id", "state"])
        return _ranked_ids(self.env, "kach_vet_article_version v JOIN kach_vet_article a ON a.version_id = v.id",
                           "a.state != 'archived'", term)


FEEDBACK_REASONS = [("technical", "Too technical"), ("missing", "Missing information"), ("not_mine", "Not for my animal"),
                    ("other", "Other"), ("problem", "Reported a problem")]


class KachVetArticleFeedback(models.Model):
    _name = "kach_vet.article.feedback"
    _description = "Was this helpful?"
    _order = "create_date desc, id desc"

    article_id = fields.Many2one("kach_vet.article", required=True, ondelete="cascade", index=True)
    partner_id = fields.Many2one("res.partner", "Customer", ondelete="set null")
    helpful = fields.Boolean()
    reason = fields.Selection(FEEDBACK_REASONS)
    comment = fields.Char()


class KachVetSynonym(models.Model):
    _name = "kach_vet.synonym"
    _description = "Search synonym"
    _order = "term"
    _rec_name = "term"

    term = fields.Char("People type", required=True)
    means = fields.Char("Also search for", required=True)

    @api.model
    def _kach_vet_expand(self, text):
        rows = self.sudo().search([])
        return [r.means.lower() for r in rows if r.term.lower() in text or text in r.term.lower()][:3]


class KachVetSaved(models.Model):
    _name = "kach_vet.saved"
    _description = "Saved item"
    _order = "create_date desc, id desc"

    partner_id = fields.Many2one("res.partner", required=True, index=True, ondelete="cascade")
    product_id = fields.Many2one("product.template", ondelete="cascade")
    article_id = fields.Many2one("kach_vet.article", ondelete="cascade")

    _sql_constraints = [("product_uniq", "unique(partner_id, product_id)", "Already saved."),
                        ("article_uniq", "unique(partner_id, article_id)", "Already saved.")]
