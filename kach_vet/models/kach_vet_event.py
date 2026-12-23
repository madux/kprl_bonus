from odoo import fields, models

EVENT_TYPES = [
    ("register", "Registration"), ("product_view", "Product viewed"), ("article_view", "Content viewed"),
    ("search", "Search"), ("question", "Question asked"), ("consultation", "Consultation requested"),
    ("app_open", "App opened"),
]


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
    state_id = fields.Many2one("res.country.state", "State / region", ondelete="set null")
    platform = fields.Char()
