import json
from datetime import datetime

import pytz

from odoo import fields
from odoo.tests import HttpCase, tagged


def today():
    """The app works in Nigeria time; the test process runs in UTC."""
    return datetime.now(pytz.timezone("Africa/Lagos")).date()


class FarmCase(HttpCase):
    """A signed-up farmer with one farm and pen, a second user, and API helpers."""

    def setUp(self):
        super().setUp()
        self.env["kach_vet.rate"].sudo().search([]).unlink()
        self.poultry = self.env.ref("kach_vet.species_poultry")
        self.state = self.env["res.country.state"].search([("country_id.code", "=", "NG")], limit=1)
        self.ada = self.signup("ada@example.com", "08031234567")
        self.ben = self.signup("ben@example.com", "08031234568")
        self.farm = self.ok("/farms", {"name": "Ada Farm", "farm_type": "broilers", "state_id": self.state.id, "lga": "Test LGA"}, self.ada)
        self.unit = self.ok("/farms/%s/units" % self.farm["id"], {
            "name": "Pen A", "species_id": self.poultry.id, "purpose": "broiler", "initial_count": 1000}, self.ada)

    def call(self, path, body=None, token=None, method=None):
        head = {"X-KachVet-Client": "test", "Content-Type": "application/json", "Authorization": "Bearer " + (token or self.ada)}
        if not token and path.startswith("/auth/"):
            del head["Authorization"]
        response = self.opener.request(method or ("GET" if body is None else "POST"), self.base_url() + "/api/v1" + path,
                                       headers=head, data=None if body is None else json.dumps(body), timeout=30)
        return response.status_code, response.json()

    def ok(self, path, body=None, token=None, method=None):
        status, payload = self.call(path, body, token, method)
        self.assertIn(status, (200, 201), payload)
        return payload["data"]

    def signup(self, email, phone):
        head = {"X-KachVet-Client": "test", "Content-Type": "application/json"}
        response = self.opener.post(self.base_url() + "/api/v1/auth/signup", headers=head, timeout=30, data=json.dumps({
            "first_name": "Test", "last_name": "Farmer", "email": email, "phone": phone,
            "password": "a-long-password", "accept_terms": True, "device": {"platform": "android"}}))
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["data"]["access_token"]


@tagged("post_install", "-at_install", "kach_vet")
class TestFarmsApi(FarmCase):

    def test_daily_record_counts_alert_and_limits(self):
        url = "/units/%s/records" % self.unit["id"]
        day = self.ok(url, {"mortality": 10, "culls": 5, "feed_kg": 100})
        self.assertEqual(day["alive"], 985)
        self.assertEqual(day["alert"], {"deaths": 10, "percent": 1.0})
        day = self.ok(url, {"mortality": 2, "feed_kg": 100})  # same date: edits, not adds
        self.assertEqual((day["alive"], day["alert"]), (998, None))
        status, payload = self.call(url, {"mortality": 5000})
        self.assertEqual(status, 400, payload)
        tomorrow = fields.Date.to_string(fields.Date.add(today(), days=2))
        self.assertEqual(self.call(url, {"date": tomorrow})[0], 400)
        self.assertEqual(self.ok("/units/%s/stats" % self.unit["id"])["alive"], 998)

    def test_strangers_get_404_and_roles_are_enforced(self):
        farm, unit = self.farm["id"], self.unit["id"]
        for path, body, method in (("/farms/%s" % farm, None, "GET"), ("/farms/%s" % farm, {"name": "X"}, "PATCH"),
                                   ("/units/%s" % unit, None, "GET"), ("/units/%s/records" % unit, {"mortality": 1}, "POST"),
                                   ("/farms/%s/members" % farm, None, "GET")):
            self.assertEqual(self.call(path, body, self.ben, method)[0], 404, path)
        self.ok("/farms/%s/members" % farm, {"phone": "08031234568", "role": "viewer"})
        member = self.env["kach_vet.farm.member"].search([("farm_id", "=", farm)])
        self.ok("/farm-invites/%s/accept" % member.token, {}, self.ben)
        self.assertEqual(self.ok("/farms/%s" % farm, token=self.ben)["role"], "viewer")
        self.assertEqual(self.call("/units/%s/records" % unit, {"mortality": 1}, self.ben)[0], 403)
        member.role = "worker"
        self.assertEqual(self.call("/units/%s/records" % unit, {"mortality": 1}, self.ben)[0], 201)
        self.assertEqual(self.call("/farms/%s" % farm, {"name": "X"}, self.ben, "PATCH")[0], 403)
        self.assertEqual(self.call("/farms/%s" % farm, token=self.ben, method="DELETE")[0], 403)
        self.ok("/members/%s" % member.id, token=self.ada, method="DELETE")
        self.assertEqual(self.call("/farms/%s" % farm, token=self.ben)[0], 404, "removed members lose access")

    def test_programme_needs_approval_and_creates_reminders(self):
        programme = self.env["kach_vet.programme"].create({
            "name": "Test programme", "species_id": self.poultry.id,
            "line_ids": [(0, 0, {"day_of_age": 7, "name": "Vaccine A"}), (0, 0, {"day_of_age": 14, "name": "Vaccine B"})]})
        url = "/programmes?species=%s&purpose=broiler" % self.poultry.id
        self.assertEqual(self.ok(url), [])
        programme.action_approve()
        self.assertEqual(len(self.ok(url)[0]["lines"]), 2)
        self.assertEqual(self.ok("/units/%s/apply-programme" % self.unit["id"], {"programme_id": programme.id})["reminders"], 2)
        status, payload = self.call("/units/%s/close" % self.unit["id"], {"reason": "sold"})
        self.assertEqual(status, 409, payload)
        self.assertEqual(self.ok("/units/%s/close" % self.unit["id"], {"reason": "sold", "confirm": True})["status"], "closed")
