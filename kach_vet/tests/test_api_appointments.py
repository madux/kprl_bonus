import hashlib
import hmac
import json
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import tagged

from . import test_api_shop as shop
from .test_api_shop import KEY, REQUESTS, Answer


@tagged("post_install", "-at_install", "kach_vet")
class TestAppointmentApi(shop.TestShopApi):
    # the shop's helpers, not its tests
    test_cart_prices_and_price_change_notice = test_shown_prices_include_tax = test_only_the_server_can_mark_an_order_paid = test_wrong_amount_is_not_a_payment = test_pay_on_delivery_is_for_key_accounts = test_prescription_only_needs_a_recommendation = None

    def setUp(self):
        super().setUp()
        self.env.ref("kach_vet.product_kach_vet_appointment").taxes_id = [(5, 0, 0)]
        self.env["kach_vet.slot"].search([]).write({"closed": True})  # only this test's times are on offer
        self.vet = self.env["hr.employee"].create({"name": "TEST Vet", "kach_vet_is_vet": True,
                                                   "kach_vet_visit_state_ids": [(6, 0, self.lagos.ids)]})
        start = fields.Datetime.now().replace(microsecond=0) + timedelta(days=3)
        self.slot = self.env["kach_vet.slot"].create(
            {"employee_id": self.vet.id, "start": start, "end": start + timedelta(minutes=30), "phone": True, "visit": True})
        self.farm = self.env["kach_vet.farm"].create({"name": "TEST farm", "partner_id": self.partner.id,
                                                      "state_id": self.lagos.id})
        self.config = self.env["ir.config_parameter"].sudo()
        for kind in ("phone", "video", "visit"):
            self.config.set_param("kach_vet.fee_%s" % kind, 0)

    def options(self, token=None):
        status, payload = self.call("/appointments/options", token=token or self.ada)
        self.assertEqual(status, 200, payload)
        return payload["data"]

    def book(self, token=None, **body):
        return self.call("/appointments", {"slot_id": self.slot.id, "type": "phone", **body}, token or self.ada)

    def test_weekly_hours_lay_out_times(self):
        other = self.env["hr.employee"].create({"name": "TEST Vet 2", "kach_vet_is_vet": True})
        hours = self.env["kach_vet.availability"].create(
            {"employee_id": other.id, "weekday": "0", "hour_from": 9, "hour_to": 10, "minutes": 30})
        times = self.env["kach_vet.slot"].search([("availability_id", "=", hours.id)])
        self.assertGreaterEqual(len(times), 6)
        self.assertEqual({(t.start.hour, t.start.minute) for t in times}, {(8, 0), (8, 30)})  # Lagos is UTC+1
        hours._kach_vet_lay_out()
        self.assertEqual(self.env["kach_vet.slot"].search_count([("availability_id", "=", hours.id)]), len(times))

    def test_a_free_time_is_booked_once_and_cancelled_in_time(self):
        self.assertEqual(self.options()["slots"][0]["types"], ["phone", "visit"])
        self.assertEqual(self.options(self.ben)["slots"][0]["types"], ["phone"])  # no farm, so no visit
        status, payload = self.book()
        self.assertEqual((status, payload["data"]["pay_url"]), (201, None), payload)
        url = "/appointments/%s" % payload["data"]["id"]
        self.assertEqual(self.book(self.ben)[0], 409)
        self.assertEqual(self.call(url, token=self.ben)[0], 404)
        self.assertEqual(self.call(url + "/cancel", {}, self.ben)[0], 404)
        self.assertEqual(self.call(url, token=self.ada)[1]["data"]["status"], "booked")
        self.slot.write({"start": fields.Datetime.now() + timedelta(minutes=90),
                         "end": fields.Datetime.now() + timedelta(minutes=120)})
        self.assertEqual(self.call(url + "/cancel", {}, self.ada)[0], 422)
        appointment = self.env["kach_vet.appointment"].browse(payload["data"]["id"])
        appointment._cron_kach_vet_appointments()
        self.assertTrue(appointment.reminded_day_on)
        self.assertFalse(appointment.reminded_hour_on)

    def test_a_fee_is_held_then_paid_or_released(self):
        self.config.set_param("kach_vet.fee_phone", 3000)
        with patch(REQUESTS, return_value=Answer({"authorization_url": "https://checkout.paystack.com/x"})) as sent:
            status, payload = self.book()
        self.assertEqual(status, 201, payload)
        self.assertEqual(sent.call_args.kwargs["json"]["amount"], 300000)
        appointment = self.env["kach_vet.appointment"].browse(payload["data"]["id"])
        self.assertEqual(appointment.state, "pending")
        self.assertEqual(self.options(self.ben)["slots"], [])
        tx = appointment.order_id.transaction_ids
        raw = json.dumps({"event": "charge.success", "data": {"status": "success", "reference": tx.reference,
                                                              "amount": 300000, "currency": "NGN", "id": 9}})
        answer = Answer({"status": "success", "reference": tx.reference, "amount": 300000, "currency": "NGN", "id": 9})
        with patch(REQUESTS, return_value=answer):
            response = self.opener.post(self.base_url() + "/api/v1/payments/paystack/webhook", data=raw, timeout=60,
                                        headers={"x-paystack-signature": hmac.new(KEY.encode(), raw.encode(), hashlib.sha512).hexdigest()})
        self.assertEqual(response.status_code, 200, response.text)
        appointment.invalidate_recordset()
        self.assertEqual(appointment.state, "booked")
        status, payload = self.call("/appointments/%s/cancel" % appointment.id, {}, self.ada)
        self.assertEqual((payload["data"]["status"], payload["data"]["refund_due"]), ("cancelled", True), payload)

    def test_an_unpaid_hold_lapses(self):
        self.config.set_param("kach_vet.fee_phone", 3000)
        with patch(REQUESTS, return_value=Answer({"authorization_url": "https://checkout.paystack.com/x"})):
            appointment = self.env["kach_vet.appointment"].browse(self.book()[1]["data"]["id"])
        appointment.hold_until = fields.Datetime.now() - timedelta(minutes=1)
        with patch(REQUESTS, return_value=Answer({"status": "abandoned"})):
            appointment._cron_kach_vet_appointments()
        self.assertEqual((appointment.state, appointment.order_id.state), ("cancelled", "cancel"))
        self.assertEqual(len(self.options(self.ben)["slots"]), 1)
