"""Shop and orders (plan "Phase 2"). The cart is a draft sales order; Odoo prices, taxes, delivers
and invoices it. Customers never touch these models directly: controllers/shop.py checks ownership."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

RX_RULES = [("case", "Sold after a KPRL professional recommends it"), ("hidden", "Not sold in the app")]
LOW_STOCK = 10
STAGES = [("placed", "Placed"), ("paid", "Paid"), ("confirmed", "Confirmed"), ("packed", "Packed"),
          ("dispatched", "Dispatched"), ("delivered", "Delivered"), ("cancelled", "Cancelled")]


class ResPartner(models.Model):
    _inherit = "res.partner"

    kach_vet_key_account = fields.Boolean("Key account (may pay on delivery)")
    kach_vet_hours = fields.Char("Opening hours", help="Shown to customers who choose pickup here.")


class ResCountryState(models.Model):
    _inherit = "res.country.state"

    kach_vet_delivery_fee = fields.Float("App delivery fee", help="Empty: no delivery to this state, pickup only.")


class ProductTemplate(models.Model):
    _inherit = "product.template"

    kach_vet_sell_online = fields.Boolean("Sell in the app")
    kach_vet_rx_rule = fields.Selection(RX_RULES, "Prescription sale rule", default="case",
                                        help="Applies to prescription-only products.")


class ProductProduct(models.Model):
    _inherit = "product.product"

    def _kach_vet_price(self, partner):
        self.ensure_one()
        pricelist = partner.sudo().property_product_pricelist
        price = pricelist._get_product_price(self, 1.0) if pricelist else self.lst_price
        return self._kach_vet_with_tax(price, partner)

    def _kach_vet_with_tax(self, amount, partner):
        """What the customer pays for `amount` of this product under Odoo's tax setup.
        Every price the app shows goes through here, so it matches the charge."""
        self.ensure_one()
        partner = partner.sudo()
        taxes = self.sudo().taxes_id.filtered(lambda t: t.company_id == self.env.company)
        position = self.env["account.fiscal.position"].sudo()._get_fiscal_position(partner)
        if position:
            taxes = position.map_tax(taxes)
        return taxes.compute_all(amount, self.env.company.currency_id, 1.0, self, partner)["total_included"]

    def _kach_vet_available(self):
        """Units free to sell, or None when Odoo does not track this product's stock."""
        self.ensure_one()
        return self.sudo().free_qty if self.sudo().type == "product" else None

    def _kach_vet_stock(self):
        available = self._kach_vet_available()
        if available is None:
            return "in"
        low = int(self.env["ir.config_parameter"].sudo().get_param("kach_vet.low_stock", LOW_STOCK))
        return "out" if available < 1 else "low" if available <= low else "in"

    def _kach_vet_recommended(self, partner):
        return bool(self.env["kach_vet.prescription"].sudo().search_count(
            [("consultation_id.partner_id", "=", partner.id), ("product_id", "=", self.product_tmpl_id.id),
             ("sent_on", "!=", False)]))

    def _kach_vet_block(self, partner, quantity=1):
        """Why this customer cannot buy `quantity` of this pack now, or None."""
        self.ensure_one()
        template = self.sudo().product_tmpl_id
        published = template.filtered_domain(template._kach_vet_published_domain())
        if not (published and template.kach_vet_sell_online and template.sale_ok and self.sudo().active
                and self._kach_vet_price(partner) > 0):
            return _("This is not sold in the app.")
        if template.kach_vet_version_id.data.get("requires_vet"):
            if template.kach_vet_rx_rule == "hidden":
                return _("Available through your vet or distributor.")
            if not self._kach_vet_recommended(partner):
                return _("A KPRL vet must recommend this first. Ask a Vet.")
        available = self._kach_vet_available()
        if available is not None and available < quantity:
            return _("Out of stock.") if available < 1 else _("Only %s left.") % int(available)
        return None


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    kach_vet_seen_price = fields.Float("Price the customer last saw")
    kach_vet_is_delivery = fields.Boolean()


class SaleOrder(models.Model):
    _inherit = "sale.order"

    kach_vet_app = fields.Boolean("KachCare app order", index=True, readonly=True, copy=False)
    kach_vet_placed_on = fields.Datetime("Placed", readonly=True, copy=False)
    kach_vet_paid_on = fields.Datetime("Paid", readonly=True, copy=False)
    kach_vet_packed_on = fields.Datetime("Packed", readonly=True, copy=False)
    kach_vet_dispatched_on = fields.Datetime("Dispatched", readonly=True, copy=False)
    kach_vet_delivered_on = fields.Datetime("Delivered", readonly=True, copy=False)
    kach_vet_fulfilment = fields.Selection([("delivery", "Delivery"), ("pickup", "Pickup at a distributor")], "How they get it")
    kach_vet_payment = fields.Selection([("paystack", "Paystack"), ("cod", "Pay on delivery")], "How they pay")
    kach_vet_stage = fields.Selection(STAGES, "App status", compute="_compute_kach_vet_stage")

    @api.depends("state", "kach_vet_paid_on", "kach_vet_packed_on", "kach_vet_dispatched_on", "kach_vet_delivered_on")
    def _compute_kach_vet_stage(self):
        for order in self:
            if order.state == "cancel":
                stage = "cancelled"
            elif order.kach_vet_delivered_on:
                stage = "delivered"
            elif order.kach_vet_dispatched_on:
                stage = "dispatched"
            elif order.kach_vet_packed_on:
                stage = "packed"
            elif order.state == "sale":
                stage = "confirmed"
            else:
                stage = "paid" if order.kach_vet_paid_on else "placed"
            order.kach_vet_stage = stage

    # ------------------------------------------------------------------ cart
    @api.model
    def _kach_vet_cart(self, partner, create=False):
        cart = self.sudo().search([("partner_id", "=", partner.id), ("kach_vet_app", "=", True),
                                   ("state", "=", "draft"), ("kach_vet_placed_on", "=", False)], limit=1)
        if not cart and create:
            cart = self.sudo().create({"partner_id": partner.id, "kach_vet_app": True})
        return cart

    def _kach_vet_set_quantity(self, variant, quantity):
        """Set how many of `variant` are in this cart; 0 removes it."""
        self.ensure_one()
        line = self.order_line.filtered(lambda x: x.product_id == variant and not x.kach_vet_is_delivery)[:1]
        if quantity <= 0:
            line.unlink()
            return
        problem = variant._kach_vet_block(self.partner_id, quantity)
        if problem:
            raise UserError(problem)
        if line:
            line.product_uom_qty = quantity
        else:
            line = self.env["sale.order.line"].sudo().create(
                {"order_id": self.id, "product_id": variant.id, "product_uom_qty": quantity})
        line.kach_vet_seen_price = line.price_unit

    def _kach_vet_refresh_prices(self):
        """Reprice a cart. Returns {line id: the price the customer saw before} for those that changed."""
        self.ensure_one()
        self._kach_vet_set_delivery(None)
        if self.order_line:
            self._recompute_prices()
        changed = {}
        for line in self.order_line:
            if line.kach_vet_seen_price and self.currency_id.compare_amounts(line.price_unit, line.kach_vet_seen_price):
                changed[line.id] = line.kach_vet_seen_price
            line.kach_vet_seen_price = line.price_unit
        return changed

    def _kach_vet_set_delivery(self, fee):
        self.ensure_one()
        self.order_line.filtered("kach_vet_is_delivery").unlink()
        if fee:
            product = self.env.ref("kach_vet.product_kach_vet_delivery").sudo()
            line = self.env["sale.order.line"].sudo().create(
                {"order_id": self.id, "product_id": product.id, "product_uom_qty": 1, "kach_vet_is_delivery": True})
            line.price_unit = fee

    # ------------------------------------------------------------------ progress
    def _kach_vet_tell(self, title):
        for order in self.filtered("kach_vet_app"):
            order.partner_id._kach_vet_notify(title, _("Order %s") % order.name, order, "system")

    def _kach_vet_invoice(self):
        for order in self.sudo().filtered(lambda o: o.state == "sale" and not o.invoice_ids):
            order._force_lines_to_invoice_policy_order()
            order.with_context(raise_if_nothing_to_invoice=False)._create_invoices(final=True).action_post()

    def _kach_vet_step(self, field, title):
        for order in self:
            if not order.kach_vet_app or order.state != "sale":
                raise UserError(_("Confirm the app order first."))
            if not order[field]:
                order.sudo()[field] = fields.Datetime.now()
                order._kach_vet_tell(title)

    def action_kach_vet_packed(self):
        self._kach_vet_step("kach_vet_packed_on", _("Your order is packed"))

    def action_kach_vet_dispatched(self):
        self._kach_vet_step("kach_vet_dispatched_on", _("Your order is on its way"))

    def action_kach_vet_delivered(self):
        self._kach_vet_step("kach_vet_delivered_on", _("Your order was delivered"))
        self.filtered(lambda o: o.kach_vet_payment == "cod")._kach_vet_invoice()


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def _action_done(self):
        result = super()._action_done()
        for order in self.filtered(lambda p: p.picking_type_code == "outgoing").sale_id:
            if order.kach_vet_app and not order.kach_vet_dispatched_on:
                order.sudo().kach_vet_dispatched_on = fields.Datetime.now()
                order._kach_vet_tell(_("Your order is on its way"))
        return result


class KachVetStockAlert(models.Model):
    _name = "kach_vet.stock.alert"
    _description = "Tell the customer when a product is back"

    partner_id = fields.Many2one("res.partner", "Customer", required=True, ondelete="cascade")
    product_id = fields.Many2one("product.product", "Product", required=True, ondelete="cascade")

    _sql_constraints = [("once", "unique(partner_id, product_id)", "Already on the list.")]

    @api.model
    def _cron_kach_vet_back_in_stock(self):
        for alert in self.sudo().search([]):
            if alert.product_id._kach_vet_stock() != "out":
                alert.partner_id._kach_vet_notify(_("Back in stock"), alert.product_id.display_name, None, "product")
                alert.unlink()
