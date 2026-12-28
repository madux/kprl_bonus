"""Paystack, as an Odoo payment provider. The customer pays on Paystack's own page; an order is only
confirmed by the signed webhook or by asking Paystack from the server, never by what a client says."""
import logging

import requests

from odoo import _, fields, models
from odoo.exceptions import UserError

from .kach_vet_utils import ca_bundle

_logger = logging.getLogger(__name__)
API = "https://api.paystack.co"


class PaymentProvider(models.Model):
    _inherit = "payment.provider"

    code = fields.Selection(selection_add=[("paystack", "Paystack")], ondelete={"paystack": "set default"})
    paystack_secret_key = fields.Char("Paystack secret key", required_if_provider="paystack", groups="base.group_system")

    def _get_default_payment_method_codes(self):
        if self.code != "paystack":
            return super()._get_default_payment_method_codes()
        return ["paystack"]

    def _kach_vet_paystack(self, method, path, payload=None):
        self.ensure_one()
        try:
            response = requests.request(
                method, API + path, json=payload, timeout=20, verify=ca_bundle(),
                headers={"Authorization": "Bearer %s" % self.sudo().paystack_secret_key})
            answer = response.json()
        except (requests.RequestException, ValueError):
            _logger.warning("KachCare: Paystack could not be reached", exc_info=True)
            raise UserError(_("The payment service can't be reached. Try again shortly."))
        if not response.ok or not answer.get("status"):
            _logger.warning("KachCare: Paystack refused %s: %s", path.split("/")[1:3], answer.get("message"))
            raise UserError(_("The payment service refused the request. Try again or contact KPRL."))
        return answer["data"]


class PaymentTransaction(models.Model):
    _inherit = "payment.transaction"

    def _kach_vet_apply(self, data):
        """`data` is Paystack's own account of a transaction. True when the money is in."""
        self.ensure_one()
        tx = self.sudo()
        if tx.state == "done":
            return True
        if data.get("status") != "success":
            if data.get("status") == "failed":
                tx._set_error(_("The payment failed."))
            return False
        if data.get("amount") != round(tx.amount * 100) or data.get("currency") != tx.currency_id.name:
            _logger.error("KachCare: payment %s does not match its order", tx.reference)
            tx._set_error(_("The amount paid does not match the order."))
            return False
        tx.provider_reference = str(data.get("id") or "")
        tx._set_done()
        order = tx.sale_order_ids[:1]
        order.kach_vet_paid_on = fields.Datetime.now()
        if order.state == "cancel":
            order.message_post(body=_("Paid after it was cancelled: refund %s.") % tx.reference)
        tx._check_amount_and_confirm_order()
        order._kach_vet_invoice()
        tx.invoice_ids = [(6, 0, order.invoice_ids.ids)]
        # creates the account payment and matches it with the invoice; Odoo's payment job retries it
        try:
            with self.env.cr.savepoint():
                tx._finalize_post_processing()
        except Exception:
            _logger.exception("KachCare: payment %s is recorded but not yet posted", tx.reference)
        order._kach_vet_tell(_("Payment received"))
        self.env["kach_vet.appointment"].sudo().search([("order_id", "=", order.id)])._kach_vet_paid()
        return True

    def _kach_vet_verify(self):
        """Ask Paystack about each unpaid attempt. True when one of them has been paid."""
        for tx in self.sudo().filtered(lambda t: t.provider_code == "paystack"):
            if tx.state == "done":
                return True
            if tx.state in ("draft", "pending"):
                if tx._kach_vet_apply(tx.provider_id._kach_vet_paystack("GET", "/transaction/verify/%s" % tx.reference)):
                    return True
        return False
