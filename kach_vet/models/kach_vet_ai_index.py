"""What the AI assistant may answer from: approved, published text only, cut into passages.

Product and article passages belong to an approved version, so withdrawing or replacing the version
takes them out of every search at once.
"""
import re
from html import unescape

from odoo import api, fields, models

KINDS = [("product", "Product label"), ("article", "Article"), ("programme", "Vaccination programme"),
         ("guideline", "Recommended care")]
PASSAGE_LENGTH = 1200
MAX_PASSAGES = 8
# the same section ids as the product page
SECTIONS = [("use", "What it's used for", ["indications"]), ("composition", "Composition", ["ingredients"]),
            ("dosage", "Dosage and how to give it", ["dosage"]),
            ("precautions", "Precautions and when not to use", ["precautions", "contraindications"]),
            ("withdrawal", "Withdrawal periods", ["withdrawal"]), ("storage", "Storage", ["storage"]),
            ("packs", "Pack sizes", ["pack_sizes"])]
# what a customer must also be able to read when a dose is found
SAFETY = ("precautions", "withdrawal")


def html_blocks(html):
    """[(is_heading, text)] in reading order; the phone app cuts articles the same way."""
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", str(html or ""))
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"(?i)<h[1-6][^>]*>", "\n\x01", text)
    text = re.sub(r"(?i)<(p|li|div|tr|ul|ol|table|blockquote)\b[^>]*>|</(p|h[1-6]|li|div|ul|ol|tr|table|blockquote)>|<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</t[dh]>\s*<t[dh][^>]*>", " | ", text)
    text = unescape(re.sub(r"<[^>]+>", "", text)).replace("\xa0", " ")
    rows = [(line.strip().startswith("\x01"), " ".join(line.replace("\x01", "").split())) for line in text.split("\n")]
    return [row for row in rows if row[1]]


class KachVetAiChunk(models.Model):
    _name = "kach_vet.ai.chunk"
    _description = "Approved passage the AI assistant may use"
    _order = "id"

    kind = fields.Selection(KINDS, required=True)
    name = fields.Char("Source", required=True)
    section = fields.Char(required=True)
    label = fields.Char("Section name")
    text = fields.Text(required=True, help="One line per statement; the assistant cites whole lines.")
    words = fields.Char(help="Species and topics, for searching.")
    product_version_id = fields.Many2one("kach_vet.product.version", ondelete="cascade", index=True)
    article_version_id = fields.Many2one("kach_vet.article.version", ondelete="cascade", index=True)
    programme_id = fields.Many2one("kach_vet.programme", ondelete="cascade", index=True)
    guideline_id = fields.Many2one("kach_vet.care.guideline", ondelete="cascade", index=True)

    # ------------------------------------------------------------------ indexing
    @api.model
    def _kach_vet_index_product(self, version):
        self.sudo().search([("product_version_id.product_id", "=", version.product_id.id)]).unlink()
        data, words = version.data or {}, ", ".join(version.species_ids.mapped("name"))
        rows = []
        for section, label, keys in SECTIONS:
            lines = []
            if section == "dosage":
                for dose in data.get("doses") or []:
                    parts = ["%s: %s" % (dose["species"], dose["dose"])]
                    parts += ["%s: %s" % (title, dose[key]) for key, title in (("route", "route"), ("duration", "duration")) if dose.get(key)]
                    lines.append("; ".join(parts))
            if section == "withdrawal":
                lines += ["%s withdrawal period: %s days" % (food, data[key]) for food, key in (
                    ("Meat", "withdrawal_meat_days"), ("Egg", "withdrawal_egg_days"), ("Milk", "withdrawal_milk_days")) if data.get(key)]
            for key in keys:
                found = [" ".join(line.split()) for line in str(data.get(key) or "").splitlines() if line.strip()]
                if found and key == "contraindications":
                    lines.append("When not to use:")
                lines += found
            if lines:
                rows.append((section, label, "\n".join(lines)))
        for faq in data.get("faqs") or []:
            rows.append(("faqs", faq["question"], "%s\n%s" % (faq["question"], " ".join((faq["answer"] or "").split()))))
        self.sudo().create([{"kind": "product", "name": version.name, "section": section, "label": label, "text": text,
                             "words": words, "product_version_id": version.id} for section, label, text in rows])

    @api.model
    def _kach_vet_index_article(self, version):
        self.sudo().search([("article_version_id.article_id", "=", version.article_id.id)]).unlink()
        words = ", ".join(version.species_ids.mapped("name") + version.topic_ids.mapped("name"))
        label, lines, rows = version.name, [], []
        if version.summary:
            lines.append(" ".join(version.summary.split()))

        def close():
            if lines:
                rows.append((label, "\n".join(lines)))
                lines.clear()

        for heading, text in html_blocks(version.body):
            if heading:
                close()
                label = text
                continue
            if sum(map(len, lines)) + len(text) > PASSAGE_LENGTH:
                close()
            lines.append(text)
        close()
        self.sudo().create([{"kind": "article", "name": version.name, "section": "s%s" % i, "label": label, "text": text,
                             "words": words, "article_version_id": version.id} for i, (label, text) in enumerate(rows)])

    @api.model
    def _kach_vet_index_programmes(self, programmes):
        self.sudo().search([("programme_id", "in", programmes.ids)]).unlink()
        self.sudo().create([{
            "kind": "programme", "name": p.name, "section": "schedule", "label": "Schedule", "words": p.species_id.name,
            "programme_id": p.id, "text": "\n".join("%s, day %s of age: %s" % (p.species_id.name, line.day_of_age, "; ".join(
                part for part in (line.name, line.route, line.notes) if part)) for line in p.line_ids),
        } for p in programmes.sudo() if p.state == "approved" and p.active and p.line_ids])

    @api.model
    def _kach_vet_index_guidelines(self, guidelines):
        self.sudo().search([("guideline_id", "in", guidelines.ids)]).unlink()

        def age(g):
            if not g.age_from_days and not g.age_to_days:
                return ""
            return " (from day %s%s)" % (g.age_from_days, " to day %s" % g.age_to_days if g.age_to_days else "")

        self.sudo().create([{
            "kind": "guideline", "name": "Recommended care: %s" % g.species_id.name, "section": "care", "label": "Recommended care",
            "words": g.species_id.name, "guideline_id": g.id, "text": "%s%s: %s" % (g.species_id.name, age(g), g.name),
        } for g in guidelines.sudo() if g.state == "approved" and g.active])

    @api.model
    def _kach_vet_index_all(self):
        """Rebuild everything; runs on each module upgrade, so content published earlier is included."""
        self = self.sudo()
        self.search([]).unlink()
        Product, Article = self.env["product.template"], self.env["kach_vet.article"]
        for product in Product.search(Product._kach_vet_published_domain()):
            self._kach_vet_index_product(product.kach_vet_version_id)
        for article in Article.search(Article._kach_vet_published_domain()):
            self._kach_vet_index_article(article.version_id)
        self._kach_vet_index_programmes(self.env["kach_vet.programme"].search([]))
        self._kach_vet_index_guidelines(self.env["kach_vet.care.guideline"].search([]))

    # ------------------------------------------------------------------ finding passages
    @api.model
    def _kach_vet_find(self, text, product=None, article=None):
        """The passages that best match `text`; those of the product or article asked from come first."""
        self = self.sudo()
        for model in (self._name, "product.template", "kach_vet.article", "kach_vet.programme", "kach_vet.care.guideline"):
            self.env[model].flush_model()
        text = " ".join(text.lower().split())[:2000]
        wider = " ".join([text] + self.env["kach_vet.synonym"]._kach_vet_expand(text))
        self.env.cr.execute("SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm'")
        # a mistyped product or disease name still finds its passages; strengths such as "20%%" are often left out
        fuzzy = "word_similarity(regexp_replace(lower(c.name), '[0-9.%%]+', '', 'g'), %(text)s)" if self.env.cr.fetchone() else "0"
        self.env.cr.execute("""
            WITH asked AS (SELECT replace(plainto_tsquery('english', %%(wider)s)::text, '&', '|')::tsquery AS q),
            ranked AS (
                SELECT c.id, ts_rank(setweight(to_tsvector('english', concat_ws(' ', c.name, c.label, c.words)), 'A')
                                     || to_tsvector('english', c.text), asked.q) AS words, %s AS alike,
                       (p.id = %%(product)s OR a.id = %%(article)s) IS TRUE AS here
                  FROM kach_vet_ai_chunk c CROSS JOIN asked
                  LEFT JOIN product_template p ON p.kach_vet_version_id = c.product_version_id
                  LEFT JOIN kach_vet_article a ON a.version_id = c.article_version_id
                 WHERE (c.kind = 'product' AND p.active AND p.kach_vet_state != 'retired')
                    OR (c.kind = 'article' AND a.state != 'archived')
                    OR c.kind IN ('programme', 'guideline'))
            SELECT id FROM ranked WHERE words > 0 OR alike >= 0.6 OR here
             ORDER BY (CASE WHEN here THEN 1 ELSE 0 END) + words + (CASE WHEN alike >= 0.6 THEN alike ELSE 0 END) DESC, id
             LIMIT %%(limit)s""" % fuzzy,
            {"text": text, "wider": wider, "product": product.id if product else 0,
             "article": article.id if article else 0, "limit": MAX_PASSAGES})
        found = self.browse([row[0] for row in self.env.cr.fetchall()])
        dosed = found.filtered(lambda c: c.section == "dosage").product_version_id
        return found | self.search([("product_version_id", "in", dosed.ids), ("section", "in", SAFETY)])

    def _kach_vet_source(self, lines):
        """What the app shows for a cited passage."""
        self.ensure_one()
        product, article = self.product_version_id.product_id, self.article_version_id.article_id
        path = "/products/%s" % product.id if product else "/learn/a/%s" % article.id if article else None
        return {"kind": self.kind, "title": self.name, "label": self.label or "", "section": self.section,
                "record_id": product.id or article.id or None, "path": path, "quote": "\n".join(lines)}


class ProductTemplate(models.Model):
    _inherit = "product.template"

    def _kach_vet_publish(self):
        super()._kach_vet_publish()
        for product in self.sudo():
            self.env["kach_vet.ai.chunk"]._kach_vet_index_product(product.kach_vet_version_id)


class KachVetArticle(models.Model):
    _inherit = "kach_vet.article"

    def _kach_vet_publish(self):
        super()._kach_vet_publish()
        for article in self.sudo():
            self.env["kach_vet.ai.chunk"]._kach_vet_index_article(article.version_id)


class KachVetProgramme(models.Model):
    _inherit = "kach_vet.programme"

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        self.env["kach_vet.ai.chunk"]._kach_vet_index_programmes(records)
        return records

    def write(self, vals):
        result = super().write(vals)
        self.env["kach_vet.ai.chunk"]._kach_vet_index_programmes(self)
        return result


class KachVetProgrammeLine(models.Model):
    _inherit = "kach_vet.programme.line"

    def write(self, vals):
        result = super().write(vals)
        self.env["kach_vet.ai.chunk"]._kach_vet_index_programmes(self.programme_id)
        return result


class KachVetCareGuideline(models.Model):
    _inherit = "kach_vet.care.guideline"

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        self.env["kach_vet.ai.chunk"]._kach_vet_index_guidelines(records)
        return records

    def write(self, vals):
        result = super().write(vals)
        self.env["kach_vet.ai.chunk"]._kach_vet_index_guidelines(self)
        return result
