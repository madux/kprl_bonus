from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models

from .res_partner import CUSTOMER_TYPES


class KachVetDashboard(models.AbstractModel):
    _name = "kach_vet.dashboard"
    _description = "KACH VetCare home dashboard"

    @api.model
    def kach_vet_dashboard(self):
        env, today = self.env, fields.Date.context_today(self)
        Partner, Animal, Farm = env["res.partner"], env["kach_vet.animal"], env["kach_vet.farm"]
        Cons, Rem, Event = env["kach_vet.consultation"], env["kach_vet.reminder"], env["kach_vet.event"]
        Product, Article = env["product.template"], env["kach_vet.article"]
        emp = env.user.employee_id
        open_dom = [("state", "not in", ("done", "cancelled"))]
        since = fields.Datetime.now() - timedelta(days=30)

        kpis = {
            "customers": Partner.search_count([("kach_vet_type", "!=", False)]),
            "animals": Animal.search_count([("status", "=", "active")]),
            "farms": Farm.search_count([]),
            "headcount": sum(Farm.search([]).mapped("headcount_current")),
            "open_cases": Cons.search_count(open_dom),
            "unassigned": Cons.search_count([("state", "=", "new")]),
            "approvals": Product.search_count([("kach_vet_state", "=", "review")]) + Article.search_count([("state", "=", "review")]),
            "reminders": Rem.search_count([("state", "in", ("scheduled", "sent")), ("due_date", "<=", today + timedelta(days=7))]),
        }

        # consultations opened per month, last 6 months
        trend = []
        start = today.replace(day=1) - relativedelta(months=5)
        for i in range(6):
            a = start + relativedelta(months=i)
            b = a + relativedelta(months=1)
            trend.append({"label": a.strftime("%b"),
                          "value": Cons.search_count([("create_date", ">=", a), ("create_date", "<", b)])})

        species = []
        for sp in env["kach_vet.species"].search([]):
            heads = sum(Farm.search([("species_id", "=", sp.id)]).mapped("headcount_current"))
            heads += Animal.search_count([("species_id", "=", sp.id), ("status", "=", "active"), ("farm_id", "=", False)])
            if heads:
                species.append({"label": sp.name, "value": heads})

        types = dict(CUSTOMER_TYPES)
        by_type = [{"label": types.get(t, _("Not set")), "value": n}
                   for t, n in Partner._read_group([("kach_vet_type", "!=", False)], ["kach_vet_type"], ["__count"])]
        by_state = sorted(({"label": s.name if s else _("No state"), "value": n}
                           for s, n in Partner._read_group([("kach_vet_type", "!=", False)], ["state_id"], ["__count"])),
                          key=lambda x: -x["value"])[:10]

        def top(event_type, field):
            rows = Event._read_group([("event_type", "=", event_type), ("create_date", ">=", since), (field, "!=", False)],
                                     [field], ["__count"], order="__count desc", limit=8)
            return [{"id": rec.id, "label": rec.display_name, "value": n} for rec, n in rows]

        searches = [{"label": q, "value": n} for q, n in Event._read_group(
            [("event_type", "=", "search"), ("create_date", ">=", since), ("query", "!=", False)],
            ["query"], ["__count"], order="__count desc", limit=8)]

        mine = Cons.search(open_dom + ["|", ("state", "=", "new"), ("vet_id", "=", emp.id or 0)],
                           order="create_date desc", limit=12)
        urg = dict(Cons._fields["urgency"].selection)
        waiting = [{"id": c.id, "title": "%s · %s" % (c.name, c.subject),
                    "sub": "%s · %s" % (c.partner_id.name, urg.get(c.urgency)),
                    "urgency": c.urgency, "mine": c.vet_id == emp} for c in mine]
        approvals = [{"id": p.id, "model": "product.template", "title": p.name, "sub": _("Product information")}
                     for p in Product.search([("kach_vet_state", "=", "review")], limit=6)]
        approvals += [{"id": a.id, "model": "kach_vet.article", "title": a.name, "sub": _("Knowledge Centre")}
                      for a in Article.search([("state", "=", "review")], limit=6)]

        attention = []
        def add(key, label, count, level):
            if count:
                attention.append({"key": key, "label": label, "count": count, "level": level})
        add("emergency", _("Emergency or urgent cases open"), Cons.search_count(open_dom + [("urgency", "!=", "normal")]), "red")
        add("unassigned", _("Consultations nobody has picked up"), kpis["unassigned"], "amber")
        add("overdue", _("Overdue care reminders"), Rem.search_count([("overdue", "=", True)]), "amber")
        add("mortality", _("Farms with mortality of 5% or more"), Farm.search_count([("mortality_rate", ">=", 5)]), "red")
        add("consent", _("Customers without data-protection consent"),
            Partner.search_count([("kach_vet_type", "!=", False), ("kach_vet_consent", "=", False)]), "violet")
        add("approvals", _("Product / content items waiting for approval"), kpis["approvals"], "blue")

        return {
            "user": env.user.name, "company": env.company.name, "is_vet": bool(emp and emp.kach_vet_is_vet),
            "kpis": kpis, "trend": trend, "species": species, "by_type": by_type, "by_state": by_state,
            "top_products": top("product_view", "product_id"), "top_articles": top("article_view", "article_id"),
            "searches": searches, "waiting": waiting, "approvals": approvals, "attention": attention,
        }

    @api.model
    def kach_vet_attention_action(self, key):
        today = fields.Date.context_today(self)
        open_dom = [("state", "not in", ("done", "cancelled"))]
        spec = {
            "emergency": ("kach_vet.consultation", _("Urgent cases"), open_dom + [("urgency", "!=", "normal")]),
            "unassigned": ("kach_vet.consultation", _("Unassigned cases"), [("state", "=", "new")]),
            "overdue": ("kach_vet.reminder", _("Overdue reminders"), [("state", "in", ("scheduled", "sent")), ("due_date", "<", today)]),
            "mortality": ("kach_vet.farm", _("High mortality"), [("mortality_rate", ">=", 5)]),
            "consent": ("res.partner", _("No consent yet"), [("kach_vet_type", "!=", False), ("kach_vet_consent", "=", False)]),
            "approvals": ("product.template", _("Products in review"), [("kach_vet_state", "=", "review")]),
        }
        model, name, domain = spec[key]
        action = {"type": "ir.actions.act_window", "name": name, "res_model": model, "domain": domain,
                  "views": [[False, "list"], [False, "form"]], "target": "current"}
        if model == "res.partner":
            action["views"] = [[self.env.ref("kach_vet.kach_vet_customer_tree").id, "list"],
                               [self.env.ref("kach_vet.kach_vet_customer_form").id, "form"]]
        if model == "product.template":
            action["views"] = [[self.env.ref("kach_vet.kach_vet_product_tree").id, "list"],
                               [self.env.ref("kach_vet.kach_vet_product_form").id, "form"]]
        return action
