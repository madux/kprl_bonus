from dateutil.relativedelta import relativedelta

from odoo import api, fields, models

EVENT_TYPES = [
    ("register", "Registration"), ("product_view", "Product viewed"), ("article_view", "Content viewed"),
    ("search", "Search"), ("question", "Question asked"), ("consultation", "Consultation requested"),
    ("app_open", "App opened"), ("screen_view", "Screen viewed"),
]
KEEP_MONTHS = 24
# what the monthly totals are broken down by; the customer and the search words are left out
TOTAL_BY = ["event_type", "screen", "product_id", "article_id", "species_id", "state_id", "platform"]


class KachVetEvent(models.Model):
    """Interaction log fed by the app through the API (basic analytics, Phase 1)."""
    _name = "kach_vet.event"
    _description = "App interaction event"
    _order = "create_date desc, id desc"

    event_type = fields.Selection(EVENT_TYPES, required=True, index=True)
    partner_id = fields.Many2one("res.partner", "Customer", index=True, ondelete="set null")
    product_id = fields.Many2one("product.template", index=True, ondelete="set null")
    article_id = fields.Many2one("kach_vet.article", "Content", index=True, ondelete="set null")
    species_id = fields.Many2one("kach_vet.species", ondelete="set null")
    query = fields.Char("Search text")
    result_count = fields.Integer("Results")
    state_id = fields.Many2one("res.country.state", "State / region", ondelete="set null")
    platform = fields.Char()
    screen = fields.Char()

    @api.autovacuum
    def _gc_events(self):
        """After 24 months, events become monthly totals with no customer attached."""
        limit = fields.Datetime.now() - relativedelta(months=KEEP_MONTHS)
        old = self.sudo().search([("create_date", "<", limit)])
        if not old:
            return
        rows = self.sudo()._read_group([("id", "in", old.ids)], ["create_date:month"] + TOTAL_BY, ["__count"])
        self.env["kach_vet.event.total"].sudo().create([
            dict({name: value.id if isinstance(value, models.BaseModel) else value
                  for name, value in zip(TOTAL_BY, row[1:-1])}, month=row[0].date(), count=row[-1])
            for row in rows])
        old.unlink()


class KachVetEventTotal(models.Model):
    _name = "kach_vet.event.total"
    _description = "Monthly usage total"
    _order = "month desc, id desc"

    month = fields.Date(required=True, index=True)
    event_type = fields.Selection(EVENT_TYPES, required=True)
    screen = fields.Char()
    product_id = fields.Many2one("product.template", ondelete="set null")
    article_id = fields.Many2one("kach_vet.article", "Content", ondelete="set null")
    species_id = fields.Many2one("kach_vet.species", ondelete="set null")
    state_id = fields.Many2one("res.country.state", "State / region", ondelete="set null")
    platform = fields.Char()
    count = fields.Integer("Events")
