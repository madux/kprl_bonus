"""Distributor routing (plan "Phase 2"): a confirmed app order is offered to every distributor covering the
state it goes to. The first to confirm gets it and fulfils it from their own stock or KPRL's warehouse.
Distributors are portal users with no rights on orders: controllers/distributor.py checks every order they open."""
from datetime import timedelta

import psycopg2
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

SOURCES = [("own", "Distributor's own stock"), ("kprl", "KPRL's warehouse")]
ROUTES = [("offered", "Waiting for a distributor"), ("distributor", "With a distributor"), ("kprl", "KPRL")]
OFFER_HOURS = 24


class ResPartner(models.Model):
    _inherit = "res.partner"

    kach_vet_cover_state_ids = fields.Many2many(
        "res.country.state", "kach_vet_distributor_state_rel", "partner_id", "state_id", "Covers states",
        domain="[('country_id.code', '=', 'NG')]",
        help="App orders going to these states are offered to this distributor, once they can sign in.")

    def _kach_vet_distributor(self):
        """The distributor this person signs in for: themselves, or the company they belong to."""
        self.ensure_one()
        partner = self.sudo()
        return (partner | partner.commercial_partner_id).filtered("kach_vet_cover_state_ids")[:1]

    def _kach_vet_distributor_people(self):
        """Who can sign in for these distributors."""
        return (self | self.child_ids).filtered("user_ids")

    def _kach_vet_tell_distributor(self, title, order):
        people = self.sudo()._kach_vet_distributor_people()
        people._kach_vet_notify(title, _("Order %s") % order.name, order, "system")
        # orders have a time limit, so they also go by email; the bell alone is only seen in the app
        for person in people.filtered("email"):
            self.env["mail.mail"].sudo().create({
                "subject": title, "email_to": person.email_formatted, "auto_delete": True,
                "body_html": Markup("<p>%s</p><p><a href='%s/app/distributor/orders/%s'>%s</a></p>") % (
                    title, order.get_base_url(), order.id, _("Open order %s") % order.name)})


class KachVetOrderOffer(models.Model):
    _name = "kach_vet.order.offer"
    _description = "Order offered to a distributor"
    _order = "id"

    order_id = fields.Many2one("sale.order", "Order", required=True, ondelete="cascade", index=True)
    partner_id = fields.Many2one("res.partner", "Distributor", required=True, ondelete="cascade", index=True)
    state = fields.Selection([("open", "Offered"), ("accepted", "Confirmed"), ("declined", "Declined"),
                              ("released", "Gave it back"), ("expired", "No answer in time"), ("closed", "Closed")],
                             "Answer", default="open", required=True)
    decided_on = fields.Datetime("Answered")
    reason = fields.Char("Reason")

    _sql_constraints = [("once", "unique(order_id, partner_id)", "Already offered to this distributor.")]


class SaleOrder(models.Model):
    _inherit = "sale.order"

    kach_vet_offer_ids = fields.One2many("kach_vet.order.offer", "order_id", "Offered to", readonly=True)
    kach_vet_route = fields.Selection(ROUTES, "Handled by", readonly=True, copy=False, index=True)
    kach_vet_offer_until = fields.Datetime("Confirm before", readonly=True, copy=False)
    kach_vet_distributor_id = fields.Many2one("res.partner", "Distributor", readonly=True, copy=False, index=True)
    kach_vet_source = fields.Selection(SOURCES, "Stock from", readonly=True, copy=False)
    kach_vet_settled_on = fields.Datetime("Settled", readonly=True, copy=False)
    kach_vet_settled_by_id = fields.Many2one("res.users", "Settled by", readonly=True, copy=False)

    # ------------------------------------------------------------------ offering
    def action_confirm(self):
        result = super().action_confirm()
        self.filtered(lambda o: o.kach_vet_app and o.kach_vet_placed_on and not o.kach_vet_route)._kach_vet_offer()
        return result

    def _kach_vet_candidates(self):
        """Distributors who may take this order. A customer who chose where to collect gets that place only."""
        self.ensure_one()
        if self.kach_vet_fulfilment == "pickup":
            found = self.partner_shipping_id.filtered("kach_vet_cover_state_ids")
        else:
            found = self.env["res.partner"].sudo().search(
                [("kach_vet_cover_state_ids", "in", self.partner_shipping_id.state_id.ids)])
        buyer = self.partner_id.commercial_partner_id
        return found.filtered(lambda p: p._kach_vet_distributor_people() and p.commercial_partner_id != buyer)

    def _kach_vet_offer(self):
        for order in self.sudo():
            if order.state != "sale" or order.kach_vet_dispatched_on or order.kach_vet_delivered_on:
                continue
            candidates = order._kach_vet_candidates()
            if not candidates:
                order.kach_vet_route = "kprl"
                continue
            order.kach_vet_offer_ids = [(5, 0, 0)] + [(0, 0, {"partner_id": p.id}) for p in candidates]
            order._kach_vet_wait(_("New order to confirm"))

    def _kach_vet_wait(self, title):
        """Start the clock for the distributors who have not answered."""
        self.ensure_one()
        hours = float(self.env["ir.config_parameter"].sudo().get_param("kach_vet.distributor_hours", OFFER_HOURS))
        self.write({"kach_vet_route": "offered", "kach_vet_offer_until": fields.Datetime.now() + timedelta(hours=hours)})
        self._kach_vet_open_offers().partner_id._kach_vet_tell_distributor(title, self)

    def _kach_vet_open_offers(self):
        return self.kach_vet_offer_ids.filtered(lambda f: f.state == "open")

    def _kach_vet_to_kprl(self, state="closed", alert=None):
        """KPRL handles these orders itself; offers still open end with `state`."""
        for order in self.sudo():
            order._kach_vet_open_offers().write({"state": state})
            order.write({"kach_vet_route": "kprl", "kach_vet_offer_until": False})
            if alert:
                order.message_post(body=alert)
                managers = self.env.ref("sales_team.group_sale_manager").sudo().users.filtered(lambda u: not u.share)
                managers.partner_id._kach_vet_notify(_("Order %s is back with KPRL") % order.name, alert, order, "system")

    @api.model
    def _cron_kach_vet_offers(self):
        late = self.sudo().search([("kach_vet_route", "=", "offered"), ("kach_vet_offer_until", "<", fields.Datetime.now())])
        for order in late:
            try:
                with self.env.cr.savepoint():
                    order._kach_vet_lock()
                    order._kach_vet_to_kprl("expired", _("No distributor confirmed in time."))
            except UserError:
                continue  # somebody is answering right now

    # ------------------------------------------------------------------ what a distributor does
    def _kach_vet_lock(self):
        """Two distributors answering together: the first one goes through, the other is told."""
        self.ensure_one()
        try:
            with self.env.cr.savepoint():
                self.env.cr.execute("SELECT kach_vet_route FROM sale_order WHERE id = %s FOR UPDATE NOWAIT", [self.id])
                route = self.env.cr.fetchone()[0]
        except (psycopg2.errors.LockNotAvailable, psycopg2.errors.SerializationFailure):
            route = None
        if route != "offered":
            raise UserError(_("Another distributor has just taken this order."))
        self.invalidate_recordset()

    def _kach_vet_answer(self, partner, state, reason=""):
        self.kach_vet_offer_ids.filtered(lambda f: f.partner_id == partner).write(
            {"state": state, "decided_on": fields.Datetime.now(), "reason": reason})

    def _kach_vet_accept(self, partner, source):
        self._kach_vet_lock()
        self._kach_vet_answer(partner, "accepted")
        self.write({"kach_vet_route": "distributor", "kach_vet_distributor_id": partner.id, "kach_vet_source": source,
                    "kach_vet_offer_until": False})
        if source == "own":  # nothing leaves KPRL's warehouse
            self.picking_ids.filtered(lambda p: p.state not in ("done", "cancel")).action_cancel()
        self.message_post(body=_("%(name)s confirmed the order. Stock from: %(stock)s.", name=partner.name,
                                 stock=dict(SOURCES)[source]))
        self._kach_vet_tell(_("%s is preparing your order") % partner.name)

    def _kach_vet_decline(self, partner, reason):
        self._kach_vet_lock()
        self._kach_vet_answer(partner, "declined", reason)
        if not self._kach_vet_open_offers():
            self._kach_vet_to_kprl(alert=_("Every distributor declined."))

    def _kach_vet_unassign(self):
        """Take the order from its distributor, putting back the KPRL delivery an own-stock order had cancelled."""
        self.ensure_one()
        if self.kach_vet_dispatched_on or self.kach_vet_delivered_on:
            raise UserError(_("This order has already been sent."))
        own = self.kach_vet_source == "own"
        self.write({"kach_vet_distributor_id": False, "kach_vet_source": False, "kach_vet_packed_on": False})
        if own:
            self.order_line._action_launch_stock_rule()

    def _kach_vet_release(self, partner, reason):
        self._kach_vet_unassign()
        self._kach_vet_answer(partner, "released", reason)
        self.message_post(body=_("%(name)s gave the order back. %(reason)s", name=partner.name, reason=reason))
        if self._kach_vet_open_offers():
            self._kach_vet_wait(_("An order is available again"))
        else:
            self._kach_vet_to_kprl(alert=_("%(name)s gave it back and no other distributor is left. %(reason)s",
                                           name=partner.name, reason=reason))

    def _kach_vet_distributor_steps(self):
        """What the distributor can do next. KPRL packs and sends what leaves its own warehouse."""
        self.ensure_one()
        if self.state != "sale" or self.kach_vet_delivered_on:
            return []
        steps = []
        if self.kach_vet_source == "own" and not self.kach_vet_dispatched_on:
            if not self.kach_vet_packed_on:
                steps.append("packed")
            elif self.kach_vet_fulfilment == "delivery":
                steps.append("dispatched")
        if self.kach_vet_dispatched_on or (self.kach_vet_source == "own" and self.kach_vet_fulfilment == "pickup"
                                           and self.kach_vet_packed_on):
            steps.append("delivered")
        if not self.kach_vet_dispatched_on:
            steps.append("release")
        return steps

    # ------------------------------------------------------------------ KPRL staff
    def _kach_vet_step(self, field, title):
        self.filtered(lambda o: o.kach_vet_route == "offered")._kach_vet_to_kprl()  # KPRL went ahead itself
        return super()._kach_vet_step(field, title)

    def _kach_vet_staff(self):
        """The same orders with sudo, for writing the offers, once the caller is known to have the right."""
        self.check_access_rights("write")
        self.check_access_rule("write")
        return self.sudo()

    def action_kach_vet_take_back(self):
        for order in self._kach_vet_staff().filtered(lambda o: o.kach_vet_route in ("offered", "distributor")):
            distributor = order.kach_vet_distributor_id
            if distributor:
                order._kach_vet_unassign()
                order._kach_vet_answer(distributor, "closed")
                distributor._kach_vet_tell_distributor(_("KPRL has taken this order back"), order)
            order._kach_vet_to_kprl()

    def action_kach_vet_offer_again(self):
        for order in self._kach_vet_staff().filtered(lambda o: o.kach_vet_app and o.kach_vet_route not in ("offered", "distributor")):
            order._kach_vet_offer()
            if order.kach_vet_route != "offered":
                raise UserError(_("No distributor who can sign in covers this place."))

    def _kach_vet_check_settler(self):
        if not self.env.user.has_group("sales_team.group_sale_manager"):
            raise UserError(_("Only a sales manager can do this."))

    def action_kach_vet_settled(self):
        self._kach_vet_check_settler()
        for order in self:
            if order.kach_vet_source != "own" or not order.kach_vet_delivered_on:
                raise UserError(_("Only orders delivered from a distributor's own stock are settled."))
        self.filtered(lambda o: not o.kach_vet_settled_on).write(
            {"kach_vet_settled_on": fields.Datetime.now(), "kach_vet_settled_by_id": self.env.uid})

    def action_kach_vet_not_settled(self):
        self._kach_vet_check_settler()
        self.write({"kach_vet_settled_on": False, "kach_vet_settled_by_id": False})

    def _action_cancel(self):
        for order in self.sudo().filtered(lambda o: o.kach_vet_route in ("offered", "distributor")):
            order.kach_vet_distributor_id._kach_vet_tell_distributor(_("An order was cancelled"), order)
            order._kach_vet_open_offers().write({"state": "closed"})
            order.write({"kach_vet_route": "kprl", "kach_vet_offer_until": False})
        return super()._action_cancel()


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def _action_done(self):
        self.filtered(lambda p: p.picking_type_code == "outgoing").sale_id.filtered(
            lambda o: o.kach_vet_route == "offered")._kach_vet_to_kprl()
        return super()._action_done()
