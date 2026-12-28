from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from .test_api_shop import ShopCase


@tagged("post_install", "-at_install", "kach_vet")
class TestDistributorApi(ShopCase):

    def setUp(self):
        super().setUp()
        self.env["res.partner"].search([("kach_vet_cover_state_ids", "!=", False)]).kach_vet_cover_state_ids = [(5, 0, 0)]
        self.oyo = self.env["res.country.state"].search([("country_id.code", "=", "NG"), ("name", "ilike", "Oyo")], limit=1)
        self.partner.kach_vet_key_account = True  # may pay on delivery, so no payment page is needed here
        self.dan, self.dan_partner = self.distributor("dan.dist@example.com", "08031230003")
        self.eve, self.eve_partner = self.distributor("eve.dist@example.com", "08031230004")

    def distributor(self, email, phone):
        token = self.signup(email, phone)
        partner = self.env["res.users"].search([("login", "=", email)]).partner_id
        partner.write({"kach_vet_type": "distributor", "kach_vet_cover_state_ids": [(6, 0, self.lagos.ids)], "state_id": self.lagos.id})
        return token, partner

    def order(self, **body):
        self.fill_cart()
        body = body or {"fulfilment": "delivery", "address_id": self.address()}
        status, payload = self.call("/checkout", dict(body, payment="cod"), self.ada)
        self.assertEqual(status, 201, payload)
        return self.env["sale.order"].browse(payload["data"]["order_id"])

    def queue(self, token, name="new"):
        status, payload = self.call("/distributor/orders?queue=" + name, token=token)
        self.assertEqual(status, 200, payload)
        return [o["id"] for o in payload["data"]["items"]]

    def act(self, token, order, step, status=200, **body):
        got, payload = self.call("/distributor/orders/%s/%s" % (order.id, step), body, token)
        self.assertEqual(got, status, payload)
        self.env.invalidate_all()
        return payload.get("data")

    def test_first_to_confirm_gets_it(self):
        order = self.order()
        self.assertEqual((self.queue(self.dan), self.queue(self.eve)), ([order.id], [order.id]))
        # before confirming, nothing says who the customer is
        seen = self.call("/distributor/orders/%s" % order.id, token=self.eve)[1]["data"]
        self.assertIsNone(seen["contact"])
        self.assertNotIn("1 Test Road", str(seen))
        self.assertNotIn("Buyer", str(seen))
        self.assertIn("Ikeja", seen["area"])
        self.act(self.dan, order, "confirm", 400, source="elsewhere")
        got = self.act(self.dan, order, "confirm", source="own")
        self.assertIn("1 Test Road", got["contact"]["address"])
        self.act(self.dan, order, "confirm", source="own")  # tapped twice
        self.act(self.eve, order, "confirm", 409, source="own")
        self.assertEqual(self.call("/distributor/orders/%s" % order.id, token=self.eve)[0], 404)
        self.assertEqual((self.queue(self.eve), self.queue(self.dan, "active")), ([], [order.id]))
        self.assertEqual(order.kach_vet_distributor_id, self.dan_partner)
        shown = self.call("/orders/%s" % order.id, token=self.ada)[1]["data"]
        self.assertEqual(shown["handled_by"]["name"], self.dan_partner.name)

    def test_others_are_told_nothing_is_here(self):
        order = self.order()
        for token in (self.ada, self.ben):
            self.assertEqual(self.call("/distributor/orders", token=token)[0], 404)
            self.act(token, order, "confirm", 404, source="own")
            self.assertFalse(self.call("/me", token=token)[1]["data"]["user"]["distributor"])
        self.eve_partner.kach_vet_cover_state_ids = [(6, 0, self.oyo.ids)]
        other = self.order()
        self.assertEqual(other.kach_vet_offer_ids.partner_id, self.dan_partner)
        self.act(self.eve, other, "confirm", 404, source="own")
        self.assertTrue(self.call("/me", token=self.dan)[1]["data"]["user"]["distributor"])

    def test_own_stock_leaves_the_warehouse_alone_and_is_settled(self):
        order = self.order()
        self.assertTrue(order.picking_ids)
        got = self.act(self.dan, order, "confirm", source="own")
        self.assertEqual(set(order.picking_ids.mapped("state")), {"cancel"})
        self.assertEqual(got["steps"], ["packed", "release"])
        self.act(self.dan, order, "delivered", 409)
        self.assertEqual(self.act(self.dan, order, "packed")["steps"], ["dispatched", "release"])
        self.assertEqual(self.act(self.dan, order, "dispatched")["steps"], ["delivered"])
        self.act(self.dan, order, "release", 409, reason="late")
        done = self.act(self.dan, order, "delivered")
        self.assertEqual((done["status"], done["steps"], done["settled"]), ("delivered", [], False))
        self.assertTrue(order.invoice_ids)
        owed = self.call("/distributor/orders?queue=done", token=self.dan)[1]["data"]
        self.assertEqual(owed["to_settle_kobo"], 550000)
        self.assertIn(order, self.env["sale.order"].search(
            [("kach_vet_source", "=", "own"), ("kach_vet_delivered_on", "!=", False), ("kach_vet_settled_on", "=", False)]))
        rep = new_test_user(self.env, "kv_rep", groups="sales_team.group_sale_salesman_all_leads")
        with self.assertRaises(UserError):
            order.with_user(rep).action_kach_vet_settled()
        boss = new_test_user(self.env, "kv_boss", groups="sales_team.group_sale_manager")
        order.with_user(boss).action_kach_vet_settled()
        self.assertEqual(order.kach_vet_settled_by_id, boss)
        self.assertEqual(self.call("/distributor/orders?queue=done", token=self.dan)[1]["data"]["to_settle_kobo"], 0)

    def test_warehouse_order_is_sent_by_kprl(self):
        order = self.order()
        self.assertEqual(self.act(self.dan, order, "confirm", source="kprl")["steps"], ["release"])
        self.assertNotIn("cancel", order.picking_ids.mapped("state"))
        order.action_kach_vet_dispatched()
        self.act(self.dan, order, "delivered")
        with self.assertRaises(UserError):
            order.action_kach_vet_settled()

    def test_decline_release_and_return_to_kprl(self):
        boss = new_test_user(self.env, "kv_boss", groups="sales_team.group_sale_manager")
        order = self.order()
        self.act(self.dan, order, "decline", reason="No stock")
        self.assertEqual((self.queue(self.dan), self.queue(self.eve)), ([], [order.id]))
        self.act(self.eve, order, "confirm", source="own")
        self.act(self.eve, order, "release", 400)
        self.act(self.eve, order, "release", reason="Van broke down")
        # nobody is left: KPRL has it, with a delivery to send again
        self.assertEqual((order.kach_vet_route, order.kach_vet_distributor_id.id), ("kprl", False))
        self.assertTrue(order.picking_ids.filtered(lambda p: p.state != "cancel"))
        alerts = self.env["mail.message"].search([("partner_ids", "in", boss.partner_id.ids), ("res_id", "=", order.id), ("model", "=", "sale.order")])
        self.assertEqual(len(alerts), 1)
        order.with_user(boss).action_kach_vet_offer_again()
        self.assertEqual(self.queue(self.dan), [order.id])
        self.act(self.dan, order, "confirm", source="own")
        order.with_user(boss).action_kach_vet_take_back()
        self.assertEqual((order.kach_vet_route, self.queue(self.dan, "active")), ("kprl", []))

    def test_release_reopens_it_to_the_others(self):
        order = self.order()
        self.act(self.dan, order, "confirm", source="own")
        self.act(self.dan, order, "release", reason="Closed today")
        self.assertEqual((self.queue(self.dan), self.queue(self.eve)), ([], [order.id]))

    def test_no_answer_in_time(self):
        order = self.order()
        left = order.kach_vet_offer_until - fields.Datetime.now()
        self.assertTrue(timedelta(hours=23) < left <= timedelta(hours=24))
        self.env["sale.order"]._cron_kach_vet_offers()
        self.assertEqual(order.kach_vet_route, "offered")
        order.kach_vet_offer_until = fields.Datetime.now() - timedelta(minutes=1)
        self.env["sale.order"]._cron_kach_vet_offers()
        self.assertEqual((order.kach_vet_route, set(order.kach_vet_offer_ids.mapped("state"))), ("kprl", {"expired"}))
        self.act(self.dan, order, "confirm", 409, source="own")

    def test_pickup_goes_to_the_place_chosen_only(self):
        self.dan_partner.kach_vet_listed = True
        order = self.order(fulfilment="pickup", pickup_id=self.dan_partner.id)
        self.assertEqual(order.kach_vet_offer_ids.partner_id, self.dan_partner)
        self.act(self.dan, order, "confirm", source="own")
        self.assertEqual(self.act(self.dan, order, "packed")["steps"], ["delivered", "release"])
        self.act(self.dan, order, "delivered")

    def test_kprl_going_ahead_or_cancelling_closes_the_offers(self):
        order = self.order()
        order.action_kach_vet_packed()
        self.assertEqual((order.kach_vet_route, self.queue(self.dan)), ("kprl", []))
        other = self.order()
        self.act(self.dan, other, "confirm", source="own")
        other._action_cancel()
        self.assertEqual(self.queue(self.dan, "active"), [])
        self.assertEqual(self.call("/distributor/orders/%s" % other.id, token=self.dan)[0], 404)

    def test_no_distributor_stays_with_kprl(self):
        (self.dan_partner | self.eve_partner).kach_vet_cover_state_ids = [(6, 0, self.oyo.ids)]
        self.assertEqual(self.order().kach_vet_route, "kprl")

    def test_paid_order_is_offered_only_once_paid(self):
        self.fill_cart()
        self.partner.kach_vet_key_account = False
        order = self.checkout()
        self.assertEqual(self.queue(self.dan), [])
        tx = order.transaction_ids
        with patch.object(type(tx), "_finalize_post_processing", lambda t: None):
            tx._kach_vet_apply({"status": "success", "amount": 550000, "currency": "NGN", "id": 1})
        self.assertEqual(self.queue(self.dan), [order.id])
        self.assertTrue(self.env["mail.mail"].sudo().search_count([("email_to", "ilike", "dan.dist@example.com")]))
