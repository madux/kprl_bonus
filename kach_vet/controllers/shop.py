"""Cart, checkout and orders (plan "Phase 2"). Portal users have no rights on sales or payments, so
the work is done with sudo, always on records filtered to the caller's own."""
import hashlib
import hmac
import json
import secrets

from odoo import _, fields, http
from odoo.http import request

from .base import ApiError, api_route, invalid, not_found, page, paging, signed_in_file
from .validators import Form


def kobo(amount):
    return int(round(amount * 100))


def _partner():
    return request.env.user.partner_id.sudo()  # sudo: the caller's own contact


def _param(key, default=""):
    return request.env["ir.config_parameter"].sudo().get_param("kach_vet.%s" % key, default)


def _provider():
    """The enabled Paystack provider, or an empty set while no key has been entered."""
    return request.env["payment.provider"].sudo().search(  # sudo: its key never leaves the server
        [("code", "=", "paystack"), ("state", "in", ("enabled", "test")), ("company_id", "=", request.env.company.id)], limit=1)


def _id(value):
    return value if isinstance(value, int) else 0


def _variant(value):
    variant = request.env["product.product"].sudo().browse(_id(value)).exists()
    if not variant or not variant.product_tmpl_id.kach_vet_is_vet_product:
        raise invalid({"product_id": _("This is not available.")})
    return variant


def _fee_kobo(state, partner):
    """The delivery fee to this state with tax, or None when KPRL does not deliver there."""
    if not state.kach_vet_delivery_fee:
        return None
    product = request.env.ref("kach_vet.product_kach_vet_delivery").sudo()
    return kobo(product._kach_vet_with_tax(state.kach_vet_delivery_fee, partner))


def _pack(variant):
    names = variant.product_template_attribute_value_ids.mapped("name")
    return ", ".join(names) or variant.product_tmpl_id.kach_vet_version_id.data.get("pack_sizes") or None


def shop_offer(template):
    """Prices, packs and whether this caller can buy. None when the product is not sold in the app."""
    if not template.kach_vet_sell_online or not template.sale_ok:
        return None
    partner = _partner() if not request.env.user._is_public() else request.env.ref("base.public_partner").sudo()
    variants = []
    for variant in template.sudo().product_variant_ids:
        price = variant._kach_vet_price(partner)
        if price > 0:
            block = None if request.env.user._is_public() else variant._kach_vet_block(partner)
            variants.append({"id": variant.id, "label": _pack(variant), "price_kobo": kobo(price),
                             "stock": variant._kach_vet_stock(), "problem": block})
    if not variants:
        return None
    return {"variants": variants, "currency": request.env.company.currency_id.name, "signed_in": not request.env.user._is_public()}


def ser_cart(cart, changed=None):
    lines = []
    for line in cart.order_line.filtered(lambda x: not x.kach_vet_is_delivery and not x.display_type):
        variant = line.product_id
        template = variant.product_tmpl_id
        version = template.kach_vet_version_id
        lines.append({
            "id": line.id, "variant_id": variant.id, "product_id": template.id, "name": version.name or template.name,
            "pack": _pack(variant), "quantity": int(line.product_uom_qty),
            "image_url": "/app/product-image/%s" % version.id if version.with_context(bin_size=True).image else None,
            "unit_price_kobo": kobo(variant._kach_vet_with_tax(line.price_unit, cart.partner_id)),
            "total_kobo": kobo(line.price_total),
            "changed_from_kobo": kobo(variant._kach_vet_with_tax(changed[line.id], cart.partner_id))
            if changed and line.id in changed else None,
            "problem": variant._kach_vet_block(cart.partner_id, line.product_uom_qty),
        })
    delivery = cart.order_line.filtered("kach_vet_is_delivery")
    items = sum(line["total_kobo"] for line in lines)
    state = cart.partner_id.state_id if cart else _partner().state_id
    return {
        "lines": lines, "count": sum(line["quantity"] for line in lines), "items_kobo": items,
        "tax_kobo": kobo(cart.amount_tax), "total_kobo": kobo(cart.amount_total) if cart else 0,
        "delivery_kobo": kobo(sum(delivery.mapped("price_total"))) if delivery else None,
        "currency": (cart.currency_id if cart else request.env.company.currency_id).name,
        "delivery_estimate_kobo": _fee_kobo(state, _partner()),
        "delivery_time": _param("delivery_time") or None,
    }


def _ser_address(partner):
    return {"id": partner.id, "street": partner.street or "", "landmark": partner.street2 or None,
            "lga": partner.kach_vet_lga or None, "state_id": partner.state_id.id or None,
            "state": partner.state_id.name or None, "phone": partner.phone or None,
            "fee_kobo": _fee_kobo(partner.state_id, partner)}


def _addresses():
    return request.env["res.partner"].sudo().search([("parent_id", "=", _partner().id), ("type", "=", "delivery")], order="id desc")


def _pickups(state_id):
    partners = request.env["res.partner"].sudo().search(  # sudo: distributors KPRL marked public
        [("kach_vet_listed", "=", True), ("state_id", "=", state_id)], order="name")
    return [{"id": p.id, "name": p.name, "phone": p.phone or p.mobile or None, "hours": p.kach_vet_hours or None,
             "address": ", ".join(x for x in (p.street, p.city, p.state_id.name) if x) or None} for p in partners]


def _order(order_id):
    order = request.env["sale.order"].sudo().search(
        [("id", "=", order_id), ("partner_id", "=", _partner().id), ("kach_vet_app", "=", True),
         ("kach_vet_placed_on", "!=", False)])
    if not order:
        raise not_found()
    return order


def _invoice(order):
    return order.invoice_ids.filtered(lambda m: m.state == "posted" and m.move_type == "out_invoice")[:1]


def ser_order_card(order):
    goods = order.order_line.filtered(lambda x: not x.kach_vet_is_delivery and not x.display_type)
    return {
        "id": order.id, "name": order.name, "placed_on": order.kach_vet_placed_on, "status": order.kach_vet_stage,
        "status_label": dict(order._fields["kach_vet_stage"].selection)[order.kach_vet_stage],
        "total_kobo": kobo(order.amount_total), "currency": order.currency_id.name,
        "summary": ", ".join(goods.mapped("product_id.name"))[:120],
    }


def ser_order(order):
    steps = [("placed", _("Placed"), order.kach_vet_placed_on)]
    if order.kach_vet_payment == "paystack":
        steps.append(("paid", _("Paid"), order.kach_vet_paid_on))
    steps += [("confirmed", _("Confirmed"), order.date_order if order.state == "sale" else None),
              ("packed", _("Packed"), order.kach_vet_packed_on),
              ("dispatched", _("Dispatched"), order.kach_vet_dispatched_on),
              ("delivered", _("Delivered"), order.kach_vet_delivered_on)]
    # a later step done means the earlier ones happened, even if nobody ticked them
    last = max((i for i, step in enumerate(steps) if step[2]), default=0)
    shipping = order.partner_shipping_id
    unpaid = order.kach_vet_payment == "paystack" and not order.kach_vet_paid_on and order.state in ("draft", "sent")
    return dict(
        ser_order_card(order), **ser_cart(order),
        fulfilment=order.kach_vet_fulfilment, payment=order.kach_vet_payment,
        to=", ".join(x for x in (shipping.name if order.kach_vet_fulfilment == "pickup" else None, shipping.street,
                                 shipping.street2, shipping.kach_vet_lga or shipping.city, shipping.state_id.name) if x),
        timeline=[{"id": key, "label": label, "at": at, "done": i <= last} for i, (key, label, at) in enumerate(steps)],
        invoice_url="/app/invoice/%s" % order.id if _invoice(order) else None,
        can_pay=unpaid, can_cancel=unpaid,
        handled_by={"name": order.kach_vet_distributor_id.name, "phone": order.kach_vet_distributor_id.phone
                    or order.kach_vet_distributor_id.mobile or None} if order.kach_vet_distributor_id else None,
    )


def _start_payment(order, back=None):
    provider = _provider()
    if not provider:
        raise ApiError(422, "business_rule", _("Online payment is not set up yet. Contact KPRL."))
    if order.currency_id.name != "NGN":
        raise ApiError(422, "business_rule", _("Online payment works in Naira only."))
    partner = order.partner_id
    if not partner.email:
        raise ApiError(422, "business_rule", _("Add an email address to your account first."))
    method = request.env.ref("kach_vet.payment_method_paystack").sudo()
    tx = request.env["payment.transaction"].sudo().create({
        "provider_id": provider.id, "payment_method_id": method.id, "amount": order.amount_total,
        "currency_id": order.currency_id.id, "partner_id": partner.id, "operation": "online_redirect",
        "reference": "%s-%s" % (order.name, secrets.token_hex(4)), "sale_order_ids": [(6, 0, order.ids)],
    })
    data = provider._kach_vet_paystack("POST", "/transaction/initialize", {
        "email": partner.email, "amount": kobo(order.amount_total), "currency": "NGN", "reference": tx.reference,
        "callback_url": back or "%s/app/orders/%s" % (request.httprequest.host_url.rstrip("/"), order.id),
    })
    return data["authorization_url"]


class KachVetShopApi(http.Controller):

    # ------------------------------------------------------------------ cart
    @api_route("/cart", rate=(240, 60))
    def cart(self, body, **params):
        cart = request.env["sale.order"]._kach_vet_cart(_partner())
        changed = cart._kach_vet_refresh_prices() if cart else {}
        return ser_cart(cart, changed)

    @api_route("/cart/count", rate=(300, 60))
    def count(self, body, **params):
        cart = request.env["sale.order"]._kach_vet_cart(_partner())
        return {"count": int(sum(cart.order_line.filtered(lambda x: not x.kach_vet_is_delivery).mapped("product_uom_qty")))}

    @api_route("/cart/lines", methods=("POST",))
    def set_line(self, body, **params):
        """{product_id: pack, quantity: how many to have}; 0 removes it; `add` adds to what is there."""
        variant = _variant(body.get("product_id"))
        quantity, more = body.get("quantity"), body.get("add")
        if not isinstance(more if quantity is None else quantity, int) or not 0 <= (more if quantity is None else quantity) <= 999:
            raise invalid({"quantity": _("Enter a number from 0 to 999.")})
        cart = request.env["sale.order"]._kach_vet_cart(_partner(), create=True)
        if quantity is None:
            quantity = int(sum(cart.order_line.filtered(lambda x: x.product_id == variant).mapped("product_uom_qty"))) + more
        cart._kach_vet_set_delivery(None)
        cart._kach_vet_set_quantity(variant, quantity)
        return ser_cart(cart)

    @api_route("/stock-alerts", methods=("POST",))
    def stock_alert(self, body, **params):
        variant = _variant(body.get("product_id"))
        Alert = request.env["kach_vet.stock.alert"].sudo()
        if not Alert.search_count([("partner_id", "=", _partner().id), ("product_id", "=", variant.id)]):
            Alert.create({"partner_id": _partner().id, "product_id": variant.id})
        return {"ok": True}

    # ------------------------------------------------------------------ checkout
    @api_route("/checkout/options")
    def options(self, body, **params):
        partner = _partner()
        state = int(params["state"]) if str(params.get("state") or "").isdigit() else partner.state_id.id
        states = request.env["res.country.state"].sudo().search([("country_id.code", "=", "NG")], order="name")  # sudo: public list
        return {
            "addresses": [_ser_address(a) for a in _addresses()],
            "states": [{"id": s.id, "name": s.name,
                        "fee_kobo": _fee_kobo(s, partner)} for s in states],
            "state_id": state or None, "pickups": _pickups(state) if state else [],
            "can_pay_online": bool(_provider()), "can_pay_on_delivery": partner.kach_vet_key_account,
            "delivery_time": _param("delivery_time") or None,
        }

    @api_route("/addresses", methods=("POST",))
    def address(self, body, **params):
        form = Form(body)
        street = form.text("street", required=True, maximum=200, label="address")
        landmark = form.text("landmark", maximum=120)
        lga = form.text("lga", required=True, maximum=80, label="LGA")
        phone = form.phone()
        state = request.env["res.country.state"].sudo().search(  # sudo: public list
            [("id", "=", _id(body.get("state_id"))), ("country_id.code", "=", "NG")])
        if not state:
            form.errors["state_id"] = _("Choose a state.")
        if form.errors:
            raise invalid(form.errors)
        if len(_addresses()) >= 10:
            raise ApiError(422, "business_rule", _("You already have 10 addresses."))
        partner = _partner()
        address = request.env["res.partner"].sudo().create({
            "parent_id": partner.id, "type": "delivery", "name": partner.name, "street": street,
            "street2": landmark or False, "kach_vet_lga": lga, "state_id": state.id,
            "country_id": state.country_id.id, "phone": phone})
        return _ser_address(address), 201

    @api_route("/checkout", methods=("POST",), rate=(20, 3600), idempotent=True)
    def checkout(self, body, **params):
        cart = request.env["sale.order"]._kach_vet_cart(_partner())
        if not cart or not cart.order_line.filtered(lambda x: not x.kach_vet_is_delivery):
            raise ApiError(422, "business_rule", _("Your cart is empty."))
        if cart._kach_vet_refresh_prices():
            # nothing is charged at a price the customer has not seen
            return {"price_changed": True}
        problems = [p for p in (line.product_id._kach_vet_block(cart.partner_id, line.product_uom_qty)
                                for line in cart.order_line) if p]
        if problems:
            raise ApiError(422, "business_rule", problems[0])
        fulfilment, payment = body.get("fulfilment"), body.get("payment")
        fee, shipping = 0, None
        if fulfilment == "delivery":
            shipping = _addresses().filtered(lambda a: a.id == body.get("address_id"))
            if not shipping:
                raise invalid({"address_id": _("Choose a delivery address.")})
            fee = shipping.state_id.kach_vet_delivery_fee
            if not fee:
                raise invalid({"address_id": _("We don't deliver to %s yet. Choose pickup.") % shipping.state_id.name})
        elif fulfilment == "pickup":
            shipping = request.env["res.partner"].sudo().search(
                [("id", "=", _id(body.get("pickup_id"))), ("kach_vet_listed", "=", True)])
            if not shipping:
                raise invalid({"pickup_id": _("Choose where to pick it up.")})
        else:
            raise invalid({"fulfilment": _("Choose delivery or pickup.")})
        if payment not in ("paystack", "cod"):
            raise invalid({"payment": _("Choose how to pay.")})
        if payment == "cod" and not cart.partner_id.kach_vet_key_account:
            raise ApiError(403, "forbidden", _("Pay on delivery is for verified key accounts."))
        cart._kach_vet_set_delivery(fee)
        cart.write({"partner_shipping_id": shipping.id, "kach_vet_fulfilment": fulfilment, "kach_vet_payment": payment,
                    "kach_vet_placed_on": fields.Datetime.now()})
        pay_url = None
        if payment == "cod":
            cart.action_confirm()
            cart._kach_vet_tell(_("Order confirmed"))
        else:
            pay_url = _start_payment(cart)
        return {"order_id": cart.id, "pay_url": pay_url}, 201

    # ------------------------------------------------------------------ orders
    @api_route("/orders")
    def orders(self, body, **params):
        limit, offset = paging(params)
        found = request.env["sale.order"].sudo().search(
            [("partner_id", "=", _partner().id), ("kach_vet_app", "=", True), ("kach_vet_placed_on", "!=", False)],
            order="kach_vet_placed_on desc, id desc", limit=limit + 1, offset=offset)
        return page(found, limit, offset, ser_order_card)

    @api_route("/orders/<int:order_id>", rate=(240, 60))
    def order(self, body, order_id, **params):
        return ser_order(_order(order_id))

    @api_route("/orders/<int:order_id>/<string:action>", methods=("POST",), rate=(30, 300))
    def act(self, body, order_id, action, **params):
        order = _order(order_id)
        unpaid = order.kach_vet_payment == "paystack" and not order.kach_vet_paid_on and order.state in ("draft", "sent")
        if action == "verify":
            order.transaction_ids._kach_vet_verify()
        elif action == "pay":
            if not unpaid or order.transaction_ids._kach_vet_verify():
                return dict(ser_order(order), pay_url=None)
            return dict(ser_order(order), pay_url=_start_payment(order))
        elif action == "cancel":
            if not unpaid or order.transaction_ids._kach_vet_verify():
                raise ApiError(409, "conflict", _("This order can no longer be cancelled here. Contact KPRL."))
            order._action_cancel()
        elif action == "reorder":
            cart = request.env["sale.order"]._kach_vet_cart(order.partner_id, create=True)
            left_out = []
            for line in order.order_line.filtered(lambda x: not x.kach_vet_is_delivery and not x.display_type):
                if line.product_id._kach_vet_block(cart.partner_id, line.product_uom_qty):
                    left_out.append(line.product_id.name)
                else:
                    cart._kach_vet_set_quantity(line.product_id, int(line.product_uom_qty))
            return {"left_out": left_out}
        else:
            raise not_found()
        return ser_order(order)

    @http.route("/app/invoice/<int:order_id>", type="http", auth="public", methods=["GET"])
    @signed_in_file
    def invoice(self, order_id):
        order = request.env["sale.order"].sudo().search(
            [("id", "=", order_id), ("partner_id", "=", _partner().id), ("kach_vet_app", "=", True)])
        invoice = _invoice(order) if order else None
        if not invoice:
            return request.not_found()
        pdf = request.env["ir.actions.report"].sudo()._render_qweb_pdf("account.account_invoices", res_ids=invoice.ids)[0]
        return request.make_response(pdf, headers=[
            ("Content-Type", "application/pdf"),
            ("Content-Disposition", 'attachment; filename="invoice-%s.pdf"' % order.name)])

    # ------------------------------------------------------------------ Paystack
    @http.route("/api/v1/payments/paystack/webhook", type="http", auth="public", methods=["POST"], csrf=False)
    def webhook(self):
        raw = request.httprequest.get_data(cache=True)
        signature = request.httprequest.headers.get("x-paystack-signature", "")
        provider = _provider()
        key = provider.paystack_secret_key if provider else None
        if not key or not hmac.compare_digest(hmac.new(key.encode(), raw, hashlib.sha512).hexdigest(), signature):
            return request.make_response("", status=401)
        event = json.loads(raw)
        data = event.get("data") or {}
        if event.get("event") == "charge.success":
            tx = request.env["payment.transaction"].sudo().search(
                [("reference", "=", str(data.get("reference"))), ("provider_id", "=", provider.id)], limit=1)
            if tx:
                tx._kach_vet_apply(data)
        return request.make_response("", status=200)
