import json

from odoo import Command
from odoo.tests import HttpCase, tagged


@tagged("post_install", "-at_install", "kach_vet")
class TestSync(HttpCase):

    def setUp(self):
        super().setUp()
        self.env["kach_vet.rate"].sudo().search([]).unlink()

    def customer(self, login):
        user = self.env["res.users"].with_context(no_reset_password=True).create({
            "name": login, "login": login, "groups_id": [Command.set([self.env.ref("base.group_portal").id])]})
        token = self.env["kach_vet.device"].sudo().issue_token(user, {"name": "Test", "platform": "android"})
        return user.partner_id, token

    def get(self, token, path):
        response = self.url_open("/api/v1" + path, headers={"Authorization": "Bearer " + token}, timeout=30)
        return response.status_code, response.json()

    def test_sync_returns_only_own_records_and_notices_changes(self):
        ada, token = self.customer("sync.ada@example.com")
        ben, _other = self.customer("sync.ben@example.com")
        poultry = self.env.ref("kach_vet.species_poultry").id
        mine, theirs = self.env["kach_vet.animal"].create(
            [{"name": "Mine", "partner_id": ada.id, "species_id": poultry},
             {"name": "Theirs", "partner_id": ben.id, "species_id": poultry}])
        status, first = self.get(token, "/sync")
        self.assertEqual(status, 200)
        data = first["data"]
        self.assertTrue(data["changed"])
        self.assertEqual(data["animals"], [mine.id])
        self.assertEqual(data["species"], [poultry])

        later = "/sync?since=2999-01-01T00:00:00Z"
        self.assertFalse(self.get(token, later)[1]["data"]["changed"])
        mine.write({"status": "sold"})
        data = self.get(token, "/sync?since=" + data["server_time"])[1]["data"]
        self.assertTrue(data["changed"])
        self.assertEqual(data["animals"], [])
        self.assertIn(["animals", mine.id], data["gone"])
        self.assertNotIn(theirs.id, [i for _kind, i in data["gone"]])
        self.assertEqual(self.get(token, "/sync?since=nonsense")[0], 400)

    def test_replayed_offline_writes_save_once(self):
        ada, token = self.customer("sync.replay@example.com")
        headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json", "Idempotency-Key": "replay-1"}
        body = json.dumps({"name": "Twice", "species_id": self.env.ref("kach_vet.species_poultry").id,
                           "client_uuid": "0b6f6a52-0000-4000-8000-000000000001"})
        first = self.url_open("/api/v1/animals", data=body, headers=headers, timeout=30)
        second = self.url_open("/api/v1/animals", data=body, headers=headers, timeout=30)
        self.assertEqual((first.status_code, first.json()["data"]["id"]), (201, second.json()["data"]["id"]))
        self.assertEqual(self.env["kach_vet.animal"].search_count([("partner_id", "=", ada.id)]), 1)
