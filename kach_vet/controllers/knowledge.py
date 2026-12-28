"""Knowledge Centre (plan S19, S20). Public; only the approved version of an article is ever served."""
from datetime import timedelta

from odoo import fields, http
from odoo.http import request
from odoo.tools import human_size

from ..models.kach_vet_article import ARTICLE_TYPES
from ..models.kach_vet_catalog import FEEDBACK_REASONS
from .base import api_route, invalid, not_found, paging
from .farms import mine_farms
from .products import MAX_LOGGED_QUERY, _event, _partner, ser_card as ser_product

SHELF_SIZE = 8
NEW_DAYS = 30
SHELVES = [("disease", "Disease guides"), ("vaccination", "Vaccination guides"), ("video", "Videos and webinars"),
           ("bulletin", "Technical bulletins"), ("new", "New this month")]
# the list's "Documents" chip covers both document types
GROUPS = {"document": ["reference", "product"]}
MAX_COMMENT = 500


def _articles():
    # sudo: only approved versions of visible articles are ever serialised from here
    return request.env["kach_vet.article"].sudo()


def _visible(article_id):
    article = _articles().search(_articles()._kach_vet_published_domain() + [("id", "=", article_id)])
    if not article:
        raise not_found()
    return article


def for_animals(partner, species=None):
    """What suits the person's own flocks and animals: [(article, reason)]. They see their own and their team's flocks."""
    units = request.env["kach_vet.unit"].search([("status", "=", "active")] + mine_farms(partner))
    animals = request.env["kach_vet.animal"].search([("partner_id", "=", partner.id), ("status", "=", "active")])
    subjects = _articles()._kach_vet_subjects(units, animals, request.env["kach_vet.species"])
    return _articles()._kach_vet_for_subjects([s for s in subjects if not species or s[0].id == species])[0]


def ser_article(article, reason=None):
    version = article.version_id
    return {"reason": reason, "id": article.id, "name": version.name, "type": version.article_type,
            "type_label": dict(ARTICLE_TYPES).get(version.article_type), "summary": version.summary or None,
            "species": [s.name for s in version.species_ids], "reading_minutes": version.reading_minutes,
            "video_duration": version.video_duration or None, "version": version.version,
            "date": version.approved_on.date() if version.approved_on else None,
            "image_url": "/app/article-image/%s" % version.id if version.with_context(bin_size=True).image else None}


def _type_domain(kind):
    if kind == "new":
        return [("version_id.approved_on", ">=", fields.Datetime.now() - timedelta(days=NEW_DAYS))]
    return [("version_id.article_type", "in", GROUPS.get(kind, [kind]))]


class KachVetKnowledgeApi(http.Controller):

    @api_route("/topics", auth="public", rate=(240, 60))
    def topics(self, body, **params):
        topics = request.env["kach_vet.topic"].sudo().search([])  # sudo: public reference list
        return {"topics": [{"id": t.id, "name": t.name} for t in topics]}

    @api_route("/articles", auth="public", rate=(240, 60))
    def articles(self, body, **params):
        limit, offset = paging(params)
        Article = _articles()
        domain = Article._kach_vet_published_domain()
        species = int(params["species"]) if str(params.get("species") or "").isdigit() else 0
        if species:
            domain.append(("version_id.species_ids", "in", [species]))
        if str(params.get("topic") or "").isdigit():
            domain.append(("version_id.topic_ids", "in", [int(params["topic"])]))
        if params.get("saved"):
            partner = _partner()
            saved = request.env["kach_vet.saved"].sudo().search([("partner_id", "=", partner.id)]) if partner else None
            domain.append(("id", "in", saved.article_id.ids if saved else []))
        newest = lambda found: found.sorted(lambda a: (a.version_id.approved_on, a.id), reverse=True)
        if params.get("shelves"):
            shelves, partner = [], _partner()
            picks = for_animals(partner, species) if partner else []
            if picks:
                shelves.append({"id": "mine", "label": "For your animals",
                                "items": [ser_article(a, reason) for a, reason in picks[:SHELF_SIZE]]})
            for kind, label in SHELVES:
                found = newest(Article.search(domain + _type_domain(kind)))[:SHELF_SIZE]
                if found:
                    shelves.append({"id": kind, "label": label, "items": [ser_article(a) for a in found]})
            return {"shelves": shelves}
        kind = params.get("type")
        if kind == "new" or kind in GROUPS or kind in dict(ARTICLE_TYPES):
            domain += _type_domain(kind)
        query = " ".join(str(params.get("q") or "").lower().split())[:MAX_LOGGED_QUERY]
        if query:
            versions = request.env["kach_vet.article.version"].sudo()._kach_vet_search_ids(query)
            by_version = {a.version_id.id: a.id for a in Article.search(domain + [("version_id", "in", versions)])}
            ids = [by_version[v] for v in versions if v in by_version]
            if len(query) >= 2 and not offset:
                _event("search", query=query, result_count=len(ids), species_id=species)
        else:
            ids = newest(Article.search(domain)).ids
        more = len(ids) > offset + limit
        return {"items": [ser_article(a) for a in Article.browse(ids[offset:offset + limit])],
                "next_cursor": str(offset + limit) if more else None, "has_more": more}

    @api_route("/articles/<int:article_id>", auth="public", rate=(240, 60))
    def article(self, body, article_id, **params):
        article = _visible(article_id)
        version, partner = article.version_id, _partner()
        _event("article_view", article_id=article.id)
        products = version.product_ids.filtered_domain(
            request.env["product.template"].sudo()._kach_vet_published_domain())
        return dict(
            ser_article(article),
            body=str(version.body or ""),
            topics=[t.name for t in version.topic_ids],
            products=[ser_product(p) for p in products],
            files=[{"name": a.name, "size": human_size(a.file_size), "url": "/app/article-file/%s/%s" % (version.id, a.id)}
                   for a in version.file_ids],
            video={"url": version.video_url, "size_mb": version.video_size_mb or None} if version.video_url else None,
            saved=bool(partner and request.env["kach_vet.saved"].sudo().search_count(
                [("partner_id", "=", partner.id), ("article_id", "=", article.id)])),
        )

    @api_route("/articles/<int:article_id>/feedback", methods=("POST",), auth="public", rate=(20, 3600))
    def feedback(self, body, article_id, **params):
        article = _visible(article_id)
        helpful, reason = body.get("helpful"), body.get("reason") or False
        if not isinstance(helpful, bool):
            raise invalid({"helpful": "Choose yes or no."})
        if reason and reason not in dict(FEEDBACK_REASONS):
            raise invalid({"reason": "Choose one of the reasons."})
        comment = body.get("comment")
        comment = comment.strip()[:MAX_COMMENT] if isinstance(comment, str) else False
        partner = _partner()
        Feedback = request.env["kach_vet.article.feedback"].sudo()  # sudo: the caller's own answer
        values = {"article_id": article.id, "partner_id": partner.id if partner else False,
                  "helpful": helpful, "reason": reason, "comment": comment}
        # one vote per signed-in customer; problem reports are all kept
        old = Feedback.search([("article_id", "=", article.id), ("partner_id", "=", partner.id),
                               ("reason", "!=", "problem")]) if partner and reason != "problem" else Feedback
        if old:
            old.write(values)
        else:
            Feedback.create(values)
        return {"received": True}


class KachVetArticleFiles(http.Controller):
    """Covers and files of visible versions. Public, like the articles."""

    def _version(self, version_id):
        version = request.env["kach_vet.article.version"].sudo().browse(version_id).exists()
        article = version.article_id
        if not version or article.version_id != version or article.state == "archived":
            raise request.not_found()
        return version

    @http.route("/app/article-image/<int:version_id>", type="http", auth="public", methods=["GET"])
    def image(self, version_id):
        record = self._version(version_id)
        return request.env["ir.binary"].sudo()._get_stream_from(record, "image").get_response()

    @http.route("/app/article-file/<int:version_id>/<int:attachment_id>", type="http", auth="public", methods=["GET"])
    def file(self, version_id, attachment_id):
        attachment = self._version(version_id).file_ids.filtered(lambda a: a.id == attachment_id)
        if not attachment:
            raise request.not_found()
        stream = request.env["ir.binary"].sudo()._get_stream_from(attachment, "raw", filename=attachment.name)
        return stream.get_response(as_attachment=True)
