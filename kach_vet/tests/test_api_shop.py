import hashlib
import hmac
import json
from unittest.mock import patch

from odoo.tests import HttpCase, tagged

REQUESTS = "odoo.addons.kach_vet.models.kach_vet_paystack.requests.request"
KEY = "sk_test_kach_vet"


class Answer:
    ok = True

    def __init__(self, data):
        self.data = data

    def json(self):
        return {"status": True, "data": self.data}


class ShopCase(HttpCase):

    def setUp(self):
        super().setUp()
        self.env["kach_vet.rate"].sudo().search([]).unlink()
        self.ada = self.signup("ada.shop@example.com", "08031230001")
        self.ben = self.signup("ben.shop@example.com", "08031230002")
        self.env["product.pricelist"].search([]).currency_id = self.env.ref("base.NGN")
        self.partner = self.env["res.users"].search([("login", "=", "ada.shop@example.com")]).partner_id
        # the accountant's choice on a real system; here the fee carries no tax so totals are easy to read
        self.env.ref("kach_vet.product_kach_vet_delivery").taxes_id = [(5, 0, 0)]
        self.lagos = self.env["res.country.state"].search([("country_id.code", "=", "NG"), ("name", "ilike", "Lagos")], limit=1)
        self.lagos.kach_vet_delivery_fee = 1500
        provider = self.env.ref("kach_vet.payment_provider_paystack")
        journal = self.env["account.journal"].search([("type", "=", "bank"), ("company_id", "=", self.env.company.id)], limit=1)
        provider.write({"paystack_secret_key": KEY, "state": "test", "journal_id": journal.id})
        species = self.env["kach_vet.species"].search([], limit=1)
        template = self.env["product.template"].create({
            "name": "TEST shop product", "kach_vet_is_vet_product": True, "kach_vet_category": "other",
            "kach_vet_species_ids": [(6, 0, species.ids)], "kach_vet_indications": "Test", "detailed_type": "consu",
            "list_price": 2000, "taxes_id": [(5, 0, 0)], "kach_vet_sell_online": True, "invoice_policy": "order"})
        template.kach_vet_state = "approved"
        self.template = template
        self.variant = template.product_variant_id

    def call(self, path, body=None, token=None, method=None, headers=None):
        head = {"X-KachVet-Client": "test", "Content-Type": "application/json", **(headers or {})}
        if token:
            head["Authorization"] = "Bearer " + token
        method = method or ("GET" if body is None else "POST")
        response = self.opener.request(method, self.base_url() + "/api/v1" + path, headers=head,
                                       data=None if body is None else json.dumps(body), timeout=60)
        return response.status_code, response.json()

    def signup(self, email, phone):
        status, payload = self.call("/auth/signup", {
            "first_name": "Test", "last_name": "Buyer", "email": email, "phone": phone,
            "password": "a-long-password", "accept_terms": True, "device": {"platform": "android"}})
        self.assertEqual(status, 201, payload)
        return payload["data"]["access_token"]

    def fill_cart(self, quantity=2):
        status, payload = self.call("/cart/lines", {"product_id": self.variant.id, "quantity": quantity}, self.ada)
        self.assertEqual(status, 200, payload)
        return payload["data"]

    def address(self):
        status, payload = self.call("/addresses", {"street": "1 Test Road", "lga": "Ikeja", "state_id": self.lagos.id,
                                                  "phone": "08031230001"}, self.ada)
        self.assertEqual(status, 201, payload)
        return payload["data"]["id"]

    def checkout(self):
        body = {"fulfilment": "delivery", "address_id": self.address(), "payment": "paystack"}
        with patch(REQUESTS, return_value=Answer({"authorization_url": "https://checkout.paystack.com/x"})) as sent:
            status, payload = self.call("/checkout", body, self.ada)
        self.assertEqual(status, 201, payload)
        self.assertEqual(sent.call_args.kwargs["json"]["amount"], 550000)
        return self.env["sale.order"].browse(payload["data"]["order_id"])


@tagged("post_install", "-at_install", "kach_vet")
class TestShopApi(ShopCase):

    def test_cart_prices_and_price_change_notice(self):
        cart = self.fill_cart()
        self.assertEqual((cart["count"], cart["total_kobo"], cart["currency"]), (2, 400000, "NGN"))
        self.template.list_price = 2500
        status, payload = self.call("/cart", token=self.ada)
        self.assertEqual(payload["data"]["lines"][0]["changed_from_kobo"], 200000, payload)
        self.assertEqual(payload["data"]["total_kobo"], 500000)
        self.assertIsNone(self.call("/cart", token=self.ada)[1]["data"]["lines"][0]["changed_from_kobo"])
        self.assertEqual(self.call("/cart", token=self.ben)[1]["data"]["lines"], [])

    def test_shown_prices_include_tax(self):
        tax = self.env["account.tax"].create({"name": "TEST 10%", "amount": 10, "amount_type": "percent",
                                              "type_tax_use": "sale", "price_include": False})
        self.template.taxes_id = [(6, 0, tax.ids)]
        self.env.ref("kach_vet.product_kach_vet_delivery").taxes_id = [(6, 0, tax.ids)]
        cart = self.fill_cart()
        self.assertEqual((cart["lines"][0]["unit_price_kobo"], cart["total_kobo"]), (220000, 440000))
        address = self.address()
        options = self.call("/checkout/options", token=self.ada)[1]["data"]
        self.assertEqual(options["addresses"][0]["fee_kobo"], 165000)
        with patch(REQUESTS, return_value=Answer({"authorization_url": "https://checkout.paystack.com/x"})) as sent:
            self.call("/checkout", {"fulfilment": "delivery", "address_id": address, "payment": "paystack"}, self.ada)
        self.assertEqual(sent.call_args.kwargs["json"]["amount"], 440000 + 165000)

    def test_only_the_server_can_mark_an_order_paid(self):
        self.fill_cart()
        order = self.checkout()
        self.assertEqual((order.state in ("draft", "sent"), order.amount_total), (True, 5500))
        url = "/orders/%s" % order.id
        self.assertEqual(self.call(url, token=self.ben)[0], 404)
        with patch(REQUESTS, return_value=Answer({"status": "abandoned"})):
            status, payload = self.call(url + "/verify", {}, self.ada)
        self.assertEqual(payload["data"]["status"], "placed", payload)

        tx = order.transaction_ids
        event = {"event": "charge.success", "data": {"status": "success", "reference": tx.reference, "amount": 550000,
                                                     "currency": "NGN", "id": 77}}
        raw = json.dumps(event)
        endpoint = self.base_url() + "/api/v1/payments/paystack/webhook"
        bad = self.opener.post(endpoint, data=raw, headers={"x-paystack-signature": "0" * 128}, timeout=60)
        self.assertEqual(bad.status_code, 401)
        self.assertFalse(order.kach_vet_paid_on)
        signature = hmac.new(KEY.encode(), raw.encode(), hashlib.sha512).hexdigest()
        for _again in (1, 2):  # Paystack may send the same event twice
            good = self.opener.post(endpoint, data=raw, headers={"x-paystack-signature": signature}, timeout=60)
            self.assertEqual(good.status_code, 200)
        order.invalidate_recordset()
        self.assertEqual((order.state, order.kach_vet_stage, tx.state), ("sale", "confirmed", "done"))
        self.assertEqual(order.invoice_ids.mapped("state"), ["posted"])
        order.action_kach_vet_delivered()
        status, payload = self.call(url, token=self.ada)
        data = payload["data"]
        self.assertTrue(all(step["done"] for step in data["timeline"]), data["timeline"])
        self.assertTrue(data["invoice_url"])
        pdf = self.base_url() + data["invoice_url"]
        self.opener.cookies.clear()
        for token, expected in ((self.ada, 200), (self.ben, 404)):
            response = self.opener.get(pdf, headers={"Authorization": "Bearer " + token}, timeout=60)
            self.assertEqual(response.status_code, expected)

    def test_wrong_amount_is_not_a_payment(self):
        self.fill_cart()
        order = self.checkout()
        reply = {"status": "success", "amount": 100, "currency": "NGN", "id": 1}
        with patch(REQUESTS, return_value=Answer(reply)):
            self.call("/orders/%s/verify" % order.id, {}, self.ada)
        order.invalidate_recordset()
        self.assertNotEqual(order.state, "sale")
        self.assertEqual(order.transaction_ids.state, "error")

    def test_pay_on_delivery_is_for_key_accounts(self):
        self.fill_cart()
        body = {"fulfilment": "delivery", "address_id": self.address(), "payment": "cod"}
        self.assertEqual(self.call("/checkout", body, self.ada)[0], 403)
        self.partner.kach_vet_key_account = True
        status, payload = self.call("/checkout", body, self.ada)
        self.assertEqual(status, 201, payload)
        self.assertEqual(self.env["sale.order"].browse(payload["data"]["order_id"]).state, "sale")

    def test_prescription_only_needs_a_recommendation(self):
        self.template.kach_vet_requires_vet = True
        self.template.kach_vet_state = "approved"
        status, payload = self.call("/cart/lines", {"product_id": self.variant.id, "quantity": 1}, self.ada)
        self.assertEqual(status, 422, payload)
        self.assertIn("recommend", payload["error"]["message"])
        offer = self.call("/products/%s" % self.template.id, token=self.ada)[1]["data"]["shop"]
        self.assertTrue(offer["variants"][0]["problem"])
