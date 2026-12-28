"""Distributor orders (plan "Distributor routing"). Distributors have no rights on sales, so the work is done
with sudo, always on orders offered to them or confirmed by them. The customer's name, phone and address are
sent only to the distributor who confirmed the order."""
import functools

from odoo import _, http
from odoo.exceptions import UserError
from odoo.http import request

from ..models.kach_vet_distributor import SOURCES
from .base import ApiError, api_route, invalid, not_found
from .shop import kobo, ser_cart, ser_order_card

ROWS = 100
REASON_LENGTH = 300


def _me():
    return request.env.user.partner_id._kach_vet_distributor()


def distributor_route(path, **options):
    """api_route for distributors only. Anyone else is told nothing is here."""
    def decorate(func):
        @functools.wraps(func)
        def guarded(self, body, **params):
            if request.env.user._is_public() or not _me():
                raise not_found()
            return func(self, body, **params)
        return api_route("/distributor" + path, **options)(guarded)
    return decorate


def _queues():
    me = _me()
    live = [("kach_vet_app", "=", True), ("state", "=", "sale")]
    mine = live + [("kach_vet_distributor_id", "=", me.id)]
    offers = request.env["kach_vet.order.offer"].sudo().search([("partner_id", "=", me.id), ("state", "=", "open")])
    return {"new": live + [("kach_vet_route", "=", "offered"), ("id", "in", offers.order_id.ids)],
            "active": mine + [("kach_vet_delivered_on", "=", False)],
            "done": mine + [("kach_vet_delivered_on", "!=", False)]}


def _find(domain, **options):
    return request.env["sale.order"].sudo().search(domain, **options)  # sudo: limited to the caller's queues


def _order(order_id, queues=("new", "active", "done")):
    every = _queues()
    for name in queues:
        order = _find(every[name] + [("id", "=", order_id)])
        if order:
            return order
    raise not_found()


def ser_row(order):
    place = order.partner_shipping_id
    own = order.kach_vet_source == "own"
    return dict(
        ser_order_card(order), fulfilment=order.kach_vet_fulfilment, payment=order.kach_vet_payment,
        area=", ".join(filter(None, [place.kach_vet_lga or place.city, place.state_id.name])) or None,
        until=order.kach_vet_offer_until or None, mine=order.kach_vet_distributor_id == _me(),
        source=order.kach_vet_source or None, source_label=dict(SOURCES).get(order.kach_vet_source),
        settled=bool(order.kach_vet_settled_on) if own and order.kach_vet_delivered_on else None)


def ser_detail(order):
    row = ser_row(order)
    cart = ser_cart(order)
    keep = ("id", "name", "pack", "quantity", "total_kobo")
    row.update(lines=[{k: line[k] for k in keep} for line in cart["lines"]], delivery_kobo=cart["delivery_kobo"],
               contact=None, steps=[])
    if row["mine"]:
        place, buyer = order.partner_shipping_id, order.partner_id
        delivery = order.kach_vet_fulfilment == "delivery"
        row.update(steps=order._kach_vet_distributor_steps(), contact={
            "name": buyer.name, "phone": (place.phone if delivery else None) or buyer.kach_vet_phone or buyer.phone or None,
            "address": ", ".join(filter(None, [place.street, place.street2, place.kach_vet_lga or place.city, place.state_id.name]))
            if delivery else None})
    return row


def _reason(body, required=False):
    reason = str(body.get("reason") or "").strip()
    if required and not reason:
        raise invalid({"reason": _("Give a reason.")})
    if len(reason) > REASON_LENGTH:
        raise invalid({"reason": _("Use no more than %s characters.") % REASON_LENGTH})
    return reason


class KachVetDistributorApi(http.Controller):

    @distributor_route("/orders", rate=(240, 60))
    def orders(self, body, **params):
        queues = _queues()
        queue = params.get("queue") or "new"
        if queue not in queues:
            raise not_found()
        order = {"new": "kach_vet_offer_until, id", "active": "kach_vet_placed_on, id", "done": "kach_vet_delivered_on desc, id desc"}
        owed = _find(queues["done"] + [("kach_vet_source", "=", "own"), ("kach_vet_settled_on", "=", False)])
        return {"items": [ser_row(o) for o in _find(queues[queue], order=order[queue], limit=ROWS)],
                "counts": {"new": len(_find(queues["new"])), "active": len(_find(queues["active"]))},
                "to_settle_kobo": kobo(sum(owed.mapped("amount_total"))), "states": _me().kach_vet_cover_state_ids.mapped("name")}

    @distributor_route("/orders/<int:order_id>", rate=(240, 60))
    def order(self, body, order_id, **params):
        return ser_detail(_order(order_id))

    @distributor_route("/orders/<int:order_id>/confirm", methods=("POST",))
    def confirm(self, body, order_id, **params):
        if body.get("source") not in dict(SOURCES):
            raise invalid({"source": _("Choose where the stock comes from.")})
        order = self._offered(order_id)
        if order.kach_vet_distributor_id != _me():  # a second tap on Confirm changes nothing
            try:
                order._kach_vet_accept(_me(), body["source"])
            except UserError as error:
                raise ApiError(409, "conflict", str(error))
        return ser_detail(order)

    @distributor_route("/orders/<int:order_id>/decline", methods=("POST",))
    def decline(self, body, order_id, **params):
        reason = _reason(body)
        order = self._offered(order_id)
        if order.kach_vet_distributor_id == _me():
            raise ApiError(409, "conflict", _("You have already confirmed this order."))
        try:
            order._kach_vet_decline(_me(), reason)
        except UserError as error:
            raise ApiError(409, "conflict", str(error))
        return {"ok": True}

    def _offered(self, order_id):
        """An order this distributor may answer. One they were offered but lost is a conflict, not a mystery."""
        try:
            return _order(order_id, ("new", "active"))
        except ApiError:
            offered = request.env["kach_vet.order.offer"].sudo().search_count(
                [("partner_id", "=", _me().id), ("order_id", "=", order_id), ("state", "in", ("open", "expired", "closed"))])
            if offered:
                raise ApiError(409, "conflict", _("This order is no longer available."))
            raise

    @distributor_route("/orders/<int:order_id>/<string:step>", methods=("POST",))
    def step(self, body, order_id, step, **params):
        if step not in ("packed", "dispatched", "delivered", "release"):
            raise not_found()
        order = _order(order_id, ("active",))
        if step not in order._kach_vet_distributor_steps():
            raise ApiError(409, "conflict", _("That cannot be done now. Reload to see the latest."))
        if step == "release":
            order._kach_vet_release(_me(), _reason(body, required=True))
            return {"ok": True}
        getattr(order, "action_kach_vet_%s" % step)()
        return ser_detail(order)
