"""Home (plan S5): everything the screen needs in one call."""
from datetime import timedelta

from odoo import http
from odoo.http import request

from ..models.kach_vet_consultation import OPEN as CASE_OPEN
from ..models.kach_vet_reminder import OPEN as DUE_OPEN
from .animals import ser_animal
from .base import api_route
from .consultations import ser_card as ser_case
from .farms import LOG, _role, _today, mine_farms, ser_unit
from .knowledge import ser_article
from .products import ser_card as ser_product
from .reminders import ser_reminder

DUE_DAYS, DUE_ROWS, CASE_ROWS, ARTICLES = 7, 3, 2, 4
# what a withdrawal period stops, by the fields of the approved product
WITHDRAWN = (("meat", "meat"), ("milk", "milk"), ("egg", "eggs"))


def _due(partner):
    Reminder = request.env["kach_vet.reminder"]
    domain = [("partner_id", "=", partner.id), ("state", "in", DUE_OPEN)]
    # oldest date first, so overdue rows lead
    soon = Reminder.search(domain + [("due_date", "<=", _today() + timedelta(days=DUE_DAYS))],
                           order="due_date, due_at, id", limit=DUE_ROWS)
    return {"items": [ser_reminder(r) for r in soon], "total": Reminder.search_count(domain)}


def _withdrawal(partner, units, animals):
    """The first animal or flock that still has a withdrawal period running."""
    today = _today()
    # sudo: records of the caller's own animals and visible flocks only
    records = request.env["kach_vet.health.record"].sudo().search(
        [("withdrawal_end_date", ">=", today), "|", ("animal_id", "in", animals.ids), ("unit_id", "in", units.ids)],
        order="withdrawal_end_date desc")
    for record in records:
        data = record.product_id.kach_vet_version_id.data or {}
        last = record.end_date or record.date
        poultry = record.species_id.kind == "poultry"
        stopped = {}
        for key, word in WITHDRAWN:
            days = data.get("withdrawal_%s_days" % key) or 0
            until = last + timedelta(days=days)
            if not days or until < today or (key == "egg" and not poultry) or (key == "milk" and poultry):
                continue
            stopped.setdefault(until, []).append(word)
        if not stopped:
            continue
        subject = record.unit_id or record.animal_id
        parts = ["%s until %s %s" % (" or ".join(words), until.day, until.strftime("%b")) for until, words in sorted(stopped.items())]
        return {"kind": "withdrawal", "text": "%s: don't sell %s" % (subject.name, ", ".join(parts)),
                "path": "/%s/%s" % ("units" if record.unit_id else "animals", subject.id)}
    return None


def _banner(partner, cases, units, animals):
    """One at a time: a vet's reply, then overdue care, then withdrawal."""
    replied = next((c for c in (ser_case(case) for case in cases) if c["unread"]), None)
    if replied:
        return {"kind": "vet_reply", "text": "A vet replied: %s" % replied["subject"], "path": "/vet/cases/%s" % replied["id"]}
    overdue = request.env["kach_vet.reminder"].search_count(
        [("partner_id", "=", partner.id), ("state", "in", DUE_OPEN), ("due_date", "<", _today())])
    if overdue:
        text = "1 care task is overdue" if overdue == 1 else "%s care tasks are overdue" % overdue
        return {"kind": "overdue", "text": text, "path": "/reminders"}
    withdrawal = _withdrawal(partner, units, animals)
    if withdrawal:
        return withdrawal
    partner = partner.sudo()
    if request.env.user.share and partner.email_normalized and not partner.kach_vet_email_verified:
        return {"kind": "email", "text": "Confirm your email address", "path": "/account"}
    return None


def _unit_card(unit):
    today = _today()
    day = unit.daily_ids.filtered(lambda d: d.date == today)
    return dict(ser_unit(unit), deaths_today=sum(day.mapped("mortality")), can_log=_role(unit.farm_id) in LOG)


def _species(partner, units, animals):
    """What the person keeps, most relevant first."""
    return partner.kach_vet_species_ids | units.species_id | animals.species_id


def _learn(species, units, animals):
    """Articles that suit an animal's age or the season first, then others about the main species."""
    Article = request.env["kach_vet.article"].sudo()  # sudo: only approved public versions are serialised
    picks, rest = Article._kach_vet_for_subjects(Article._kach_vet_subjects(units, animals, species))
    main = species[:1]
    rest = rest.filtered(lambda a: main in a.version_id.species_ids)
    if not picks and not rest:
        main = species.browse()
        rest = Article.search(Article._kach_vet_published_domain()).sorted(
            lambda a: (a.version_id.approved_on, a.id), reverse=True)
    items = [ser_article(a, reason) for a, reason in picks] + [ser_article(a) for a in rest[:ARTICLES]]
    return {"species": main.name or None, "personal": bool(picks), "items": items[:ARTICLES]}


def _spotlight(species, units, animals):
    """One approved product picked by KPRL's approved rules (species, stage, age, season). No AI."""
    Rule = request.env["kach_vet.recommendation.rule"].sudo()  # sudo: rules are staff records; only the product leaves
    Product = request.env["product.template"].sudo()
    today = _today()
    for one in species:
        group = units.filtered(lambda u: u.species_id == one)[:1]
        age = group._kach_vet_age_days() if group else None
        born = today - timedelta(days=age) if age is not None else animals.filtered(lambda a: a.species_id == one)[:1].birth_date
        for rule in Rule._kach_vet_match(one, birth_date=born, stage=group.production_stage or None):
            if rule.season_id and not rule.season_id._kach_vet_in_force(today):
                continue
            product = Product.search(Product._kach_vet_published_domain() + [("id", "=", rule.product_id.id)])
            if product:
                return ser_product(product)
    return None


class KachVetHomeApi(http.Controller):

    @api_route("/home", rate=(240, 60))
    def home(self, body, **params):
        partner = request.env.user.partner_id
        units = request.env["kach_vet.unit"].search([("status", "=", "active")] + mine_farms(partner))
        animals = request.env["kach_vet.animal"].search([("partner_id", "=", partner.id), ("status", "=", "active")])
        # sudo: filtered to the caller's own cases
        cases = request.env["kach_vet.consultation"].sudo().search(
            [("partner_id", "=", partner.id), ("state", "in", CASE_OPEN + ("resolved",))], order="write_date desc")
        running = cases.filtered(lambda c: c.state in CASE_OPEN)
        species = _species(partner, units, animals)
        return {
            "banner": _banner(partner, cases, units, animals),
            "due": _due(partner),
            "units": [_unit_card(u) for u in units],
            "pets": [ser_animal(a) for a in animals],
            "cases": [ser_case(c) for c in running[:CASE_ROWS]],
            "learn": _learn(species, units, animals),
            "spotlight": _spotlight(species, units, animals),
        }
