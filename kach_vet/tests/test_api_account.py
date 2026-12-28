import base64
import json
from datetime import timedelta

from odoo import fields
from odoo.tests import tagged

from .test_api_farms import FarmCase, today

PASSWORD = "a-long-password"


@tagged("post_install", "-at_install", "kach_vet")
class TestAccountApi(FarmCase):

    def partner(self, email="ada@example.com"):
        return self.env["res.users"].with_context(active_test=False).search([("login", "=", email)]).partner_id

    def code_for(self, phone):
        """Give the newest code for `phone` a known value."""
        otp = self.env["kach_vet.otp"].search([("phone", "=", phone), ("used", "=", False)], limit=1)
        otp.code_hash = self.env["kach_vet.otp"]._hash(otp.salt, "123456")
        return "123456"

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].set_param("kach_vet.otp_debug", "1")

    def test_profile(self):
        data = self.ok("/me/profile", token=self.ada)
        self.assertEqual(data["account_type"], "customer")
        data = self.ok("/me/profile", {"has_farm": True, "lga": "Nsukka"}, self.ada, method="PATCH")
        self.assertEqual((data["account_type"], data["lga"]), ("farmer", "Nsukka"))
        status, body = self.call("/me/profile", {"email": "new@example.com", "password": "wrong-password"},
                                 self.ada, method="PATCH")
        self.assertIn("password", body["error"]["fields"])
        status, body = self.call("/me/profile", {"email": "ben@example.com", "password": PASSWORD},
                                 self.ada, method="PATCH")
        self.assertIn("email", body["error"]["fields"])
        partner = self.partner()
        partner.kach_vet_email_confirmed = partner.email_normalized
        data = self.ok("/me/profile", {"email": "new@example.com", "password": PASSWORD}, self.ada, method="PATCH")
        self.assertFalse(data["email_verified"], "a changed address is asked to confirm again")
        self.assertEqual(self.partner("new@example.com"), partner)

    def test_preferences_and_quiet_hours(self):
        data = self.ok("/me/preferences", token=self.ada)
        self.assertTrue(data["notifications"]["reminder"]["sms"])
        self.assertFalse(data["notifications"]["case"]["email"])
        self.assertEqual((data["quiet"]["start"], data["quiet"]["end"]), ("21:00", "06:00"))
        reminder = self.env["kach_vet.reminder"].create({
            "name": "Feed check", "partner_id": self.partner().id, "unit_id": self.unit["id"], "source": "user",
            "due_date": today() + timedelta(days=2), "due_time": 7.0})
        self.assertEqual(reminder.next_notify_at.hour, 6, "07:00 in Lagos")
        self.ok("/me/preferences", {"quiet": {"end": "09:30"}, "notifications": {"case": {"email": True}}},
                self.ada, method="PATCH")
        self.assertEqual((reminder.next_notify_at.hour, reminder.next_notify_at.minute), (8, 30))
        self.assertTrue(self.ok("/me/preferences", token=self.ada)["notifications"]["case"]["email"])
        self.assertFalse(self.ok("/me/preferences", token=self.ben)["notifications"]["case"]["email"])
        status, _body = self.call("/me/preferences", {"quiet": {"start": "25:00"}}, self.ada, method="PATCH")
        self.assertEqual(status, 400)

    def test_consent_is_append_only_and_policy_asks_again(self):
        self.assertFalse(self.ok("/me", token=self.ada)["user"]["needs_consent"])
        self.ok("/me/consents", {"type": "analytics", "granted": True}, self.ada)
        data = self.ok("/me/consents", {"type": "analytics", "granted": False}, self.ada)
        self.assertFalse(data["consents"]["analytics"])
        rows = self.env["kach_vet.consent"].search(
            [("partner_id", "=", self.partner().id), ("consent_type", "=", "analytics")])
        self.assertEqual(rows.mapped("granted"), [False, True])
        self.env["ir.config_parameter"].set_param("kach_vet.policy_version", "2.0")
        self.assertTrue(self.ok("/me", token=self.ada)["user"]["needs_consent"])
        self.ok("/me/consents", {"accept_policy": True}, self.ada)
        self.assertFalse(self.ok("/me", token=self.ada)["user"]["needs_consent"])

    def test_devices(self):
        rows = self.ok("/me/sessions", token=self.ada)
        self.assertEqual([r["current"] for r in rows], [True])
        second = self.ok("/auth/login", {"email": "ada@example.com", "password": PASSWORD,
                                         "device": {"name": "Tecno Spark 10", "platform": "android"}})["access_token"]
        rows = self.ok("/me/sessions", token=second)
        self.assertEqual(len(rows), 2)
        other = next(r for r in rows if not r["current"])
        self.assertEqual(self.call("/me/sessions/%s" % other["id"], token=self.ben, method="DELETE")[0], 404)
        self.ok("/me/sessions/%s" % other["id"], token=second, method="DELETE")
        self.assertEqual(self.call("/me/sessions", token=self.ada)[0], 401)

    def test_browser_session_can_be_ended(self):
        head = {"X-KachVet-Client": "test", "Content-Type": "application/json"}
        url = self.base_url() + "/api/v1"
        response = self.opener.post(url + "/auth/login", headers=head, timeout=30,
                                    data=json.dumps({"email": "ada@example.com", "password": PASSWORD}))
        self.assertEqual(response.status_code, 200, response.text)
        rows = self.opener.get(url + "/me/sessions", timeout=30).json()["data"]
        mine = next(r for r in rows if r["current"])
        self.assertEqual(mine["platform"], "web")
        self.env["kach_vet.device"].browse(mine["id"]).revoke()
        self.assertEqual(self.opener.get(url + "/me/sessions", timeout=30).status_code, 401)

    def test_export(self):
        self.ok("/me/export", {}, self.ada)
        record = self.env["kach_vet.data.request"].search([("partner_id", "=", self.partner().id)])
        self.ok("/me/export", {}, self.ada)
        self.assertEqual(self.env["kach_vet.data.request"].search_count([("partner_id", "=", self.partner().id)]), 1)
        self.env["kach_vet.data.request"]._cron_kach_vet_data_requests()
        self.assertEqual(record.state, "done", record.note)
        export = self.ok("/me/export", token=self.ada)["export"]
        self.assertEqual(len(export["files"]), 2)
        data = json.loads(base64.b64decode(record.attachment_ids.filtered(lambda a: a.name.endswith(".json")).datas))
        self.assertEqual(data["profile"]["email"], "ada@example.com")
        self.assertEqual([f["name"] for f in data["farms"]], [self.farm_record().name])
        self.assertFalse(self.ok("/me/export", token=self.ben)["export"])

    def farm_record(self):
        return self.env["kach_vet.farm"].search([("partner_id", "=", self.partner().id)])

    def test_phone_change_needs_both_codes(self):
        old = self.partner().kach_vet_phone
        new = "+2348039999999"
        self.assertTrue(self.ok("/me/phone", {"phone": new}, self.ada)["sent_to_old"])
        new_code, old_code = self.code_for(new), self.code_for(old)
        wrong = self.ok("/me/phone", {"phone": new, "code": "000000", "old_code": old_code}, self.ada)
        self.assertEqual((wrong["ok"], wrong["field"]), (False, "code"))
        self.assertTrue(self.ok("/me/phone", {"phone": new, "code": new_code, "old_code": old_code}, self.ada)["ok"])
        self.assertEqual(self.partner().kach_vet_phone, new)

    def test_deletion(self):
        partner = self.partner()
        farm = self.farm_record()
        state = self.ok("/me/delete-request", token=self.ada)
        self.assertEqual((state["cases"], state["farms"]), ([], []))
        member = self.env["kach_vet.farm.member"].create(
            {"farm_id": farm.id, "phone": "+2348030000077", "role": "worker", "state": "active",
             "partner_id": self.partner("ben@example.com").id})
        self.assertEqual(self.call("/me/delete-request", {}, self.ada)[0], 409)
        member.unlink()
        self.ok("/me/delete-request", {}, self.ada)
        self.ok("/me/delete-request", {"code": self.code_for(partner.kach_vet_phone)}, self.ada)
        self.assertEqual(self.call("/me/profile", token=self.ada)[0], 401, "every session ends")
        record = self.env["kach_vet.data.request"].search([("partner_id", "=", partner.id)])
        self.assertEqual(record.state, "pending")

        # signing in again keeps the account
        login = self.ok("/auth/login", {"email": "ada@example.com", "password": PASSWORD, "device": {"name": "Phone"}})
        self.assertTrue(login["deletion_cancelled"])
        self.assertEqual(record.state, "cancelled")

        again = self.env["kach_vet.data.request"].create({"partner_id": partner.id, "kind": "delete"})
        self.env["kach_vet.data.request"]._cron_kach_vet_data_requests()
        self.assertEqual(again.state, "pending", "not before the grace period ends")
        again.due_at = fields.Datetime.now()
        self.env["kach_vet.data.request"]._cron_kach_vet_data_requests()
        self.assertEqual(again.state, "done", again.note)
        self.assertEqual((partner.name, partner.email, partner.kach_vet_phone, partner.active),
                         ("Deleted user", False, False, False))
        self.assertFalse(farm.exists())
        self.assertFalse(partner.with_context(active_test=False).user_ids.active)
        self.assertTrue(self.env["kach_vet.consent"].search_count([("partner_id", "=", partner.id)]))
        self.assertEqual(self.call("/me/profile", token=login["access_token"])[0], 401)
        self.assertTrue(self.partner("ben@example.com").active)
