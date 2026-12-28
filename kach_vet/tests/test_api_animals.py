import json

from odoo import fields
from odoo.tests import HttpCase, tagged

from .test_api_farms import today


@tagged("post_install", "-at_install", "kach_vet")
class TestAnimalsApi(HttpCase):

    def setUp(self):
        super().setUp()
        self.env["kach_vet.rate"].sudo().search([]).unlink()  # counters left by earlier use of this database
        self.dog = self.env.ref("kach_vet.species_dog", raise_if_not_found=False) or self.env["kach_vet.species"].search([], limit=1)
        self.ada = self.signup("ada@example.com", "08031234567")
        self.ben = self.signup("ben@example.com", "08031234568")

    def call(self, path, body=None, token=None, method=None):
        head = {"X-KachVet-Client": "test", "Content-Type": "application/json"}
        if token:
            head["Authorization"] = "Bearer " + token
        method = method or ("GET" if body is None else "POST")
        response = self.opener.request(method, self.base_url() + "/api/v1" + path, headers=head,
                                       data=None if body is None else json.dumps(body), timeout=30)
        return response.status_code, response.json()

    def signup(self, email, phone):
        status, payload = self.call("/auth/signup", {
            "first_name": "Test", "last_name": "Owner", "email": email, "phone": phone,
            "password": "a-long-password", "accept_terms": True, "device": {"platform": "android"}})
        self.assertEqual(status, 201, payload)
        return payload["data"]["access_token"]

    def add(self, **over):
        body = dict({"name": "Bingo", "species_id": self.dog.id}, **over)
        return self.call("/animals", body, self.ada)

    def test_phone_token_opens_only_own_photo(self):
        """The mobile app loads private images with its bearer token."""
        animal = self.add()[1]["data"]
        self.env["kach_vet.animal"].browse(animal["id"]).image_1920 = (
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
        url = "%s/app/animal-photo/%s" % (self.base_url(), animal["id"])
        for token, status in ((self.ada, 200), (self.ben, 404), ("wrong-token", 404), (None, 404)):
            headers = {"Authorization": "Bearer " + token} if token else {}
            self.opener.cookies.clear()
            self.assertEqual(self.opener.get(url, headers=headers, timeout=30).status_code, status, token)

    def test_add_edit_and_duplicate_warning(self):
        status, payload = self.add(weight=20, birth_date="2024-03-12")
        self.assertEqual(status, 201, payload)
        animal = payload["data"]
        self.assertEqual(animal["weight"], 20)
        status, payload = self.add()
        self.assertEqual((status, payload["error"]["code"]), (409, "confirm_required"))
        self.assertEqual(self.add(confirm=True)[0], 201)
        status, payload = self.call("/animals/%s" % animal["id"], {"colour_markings": "Brown"}, self.ada, "PATCH")
        self.assertEqual(payload["data"]["colour_markings"], "Brown")
        self.assertEqual(payload["data"]["name"], "Bingo")

    def test_validation(self):
        status, payload = self.call("/animals", {"birth_date": "2999-01-01"}, self.ada)
        self.assertEqual(status, 400)
        self.assertEqual(set(payload["error"]["fields"]), {"name", "species_id", "birth_date"})
        self.assertEqual(self.add(name="", tag_no="NG-1")[1]["data"]["name"], "NG-1")
        self.assertEqual(self.add(tag_no="NG-1", name="Daisy")[0], 422, "tag already used")

    def test_another_customer_gets_404(self):
        animal = self.add()[1]["data"]["id"]
        event = self.call("/animals/%s/events" % animal, {"type": "note", "notes": "x"}, self.ada)[1]["data"]["id"]
        for path, body, method in (("/animals/%s" % animal, None, "GET"), ("/animals/%s" % animal, {"name": "Mine"}, "PATCH"),
                                   ("/animals/%s" % animal, None, "DELETE"), ("/animals/%s/events" % animal, None, "GET"),
                                   ("/animals/%s/events" % animal, {"type": "note"}, "POST"),
                                   ("/animals/%s/status" % animal, {"status": "sold"}, "POST"),
                                   ("/events/%s" % event, None, "DELETE")):
            self.assertEqual(self.call(path, body, self.ben, method)[0], 404, "%s %s" % (method, path))
        self.assertEqual(self.call("/animals", token=self.ben)[1]["data"]["items"], [])

    def test_events_reminder_warning_and_undo(self):
        animal = self.add(birth_date="2024-03-12")[1]["data"]["id"]
        url = "/animals/%s/events" % animal
        status, payload = self.call(url, {"type": "vaccination", "product": "Rabies", "date": "2024-01-01"}, self.ada)
        self.assertEqual(status, 400, "before birth")
        due = fields.Date.to_string(fields.Date.add(today(), days=30))
        body = {"type": "vaccination", "product": "Rabies", "next_due_date": due, "given_by": "self"}
        status, payload = self.call(url, body, self.ada)
        self.assertEqual(status, 201, payload)
        record = self.env["kach_vet.health.record"].browse(payload["data"]["id"])
        self.assertEqual(record.source, "user")
        reminder = record.reminder_id
        self.assertEqual(reminder.state, "scheduled")
        self.assertEqual(self.call(url, body, self.ada)[0], 409, "same vaccine, same day")
        self.assertEqual(self.call("/events/%s" % record.id, token=self.ada, method="DELETE")[0], 200)
        self.assertEqual(reminder.state, "cancelled")

    def test_staff_records_are_read_only_for_the_owner(self):
        animal = self.add()[1]["data"]["id"]
        record = self.env["kach_vet.health.record"].create({"animal_id": animal, "record_type": "checkup"})
        event = self.call("/animals/%s/events" % animal, token=self.ada)[1]["data"]["items"][0]
        self.assertFalse(event["editable"])
        self.assertEqual(self.call("/events/%s" % record.id, token=self.ada, method="DELETE")[0], 404)

    def test_death_cancels_reminders_after_confirmation_and_delete_restores(self):
        animal = self.add()[1]["data"]["id"]
        due = fields.Date.to_string(fields.Date.add(today(), days=30))
        self.call("/animals/%s/events" % animal, {"type": "deworming", "product": "X", "next_due_date": due}, self.ada)
        status, payload = self.call("/animals/%s/status" % animal, {"status": "deceased"}, self.ada)
        self.assertEqual(status, 409, payload)
        status, payload = self.call("/animals/%s/status" % animal, {"status": "deceased", "confirm": True}, self.ada)
        self.assertEqual(payload["data"]["reminders"], [])
        self.assertEqual(self.call("/animals?status=archived", token=self.ada)[1]["data"]["items"][0]["id"], animal)
        self.assertEqual(self.call("/animals/%s" % animal, token=self.ada, method="DELETE")[0], 200)
        self.assertEqual(self.call("/animals/%s" % animal, token=self.ada)[0], 404)
        self.assertEqual(self.call("/animals/%s/restore" % animal, {}, self.ada)[0], 200)

    def test_allergies_documents_and_cross_tenant_files(self):
        animal = self.add(allergy_list=[{"substance": "Penicillin", "severity": "severe"}])[1]["data"]
        self.assertEqual(animal["allergy_list"][0]["substance"], "Penicillin")
        url = self.base_url() + "/api/v1/animals/%s/documents" % animal["id"]
        head = {"X-KachVet-Client": "test", "Authorization": "Bearer " + self.ada}
        bad = self.opener.post(url, headers=head, files={"file": ("x.jpg", b"<html>")}, timeout=30)
        self.assertEqual(bad.status_code, 415, bad.text)
        ok = self.opener.post(url, headers=head, files={"file": ("lab.pdf", b"%PDF-1.4 test")}, timeout=30)
        self.assertEqual(ok.status_code, 201, ok.text)
        doc = ok.json()["data"]["id"]
        self.assertEqual(len(self.call("/animals/%s/documents" % animal["id"], token=self.ada)[1]["data"]), 1)
        self.assertEqual(self.call("/animals/%s/documents" % animal["id"], token=self.ben)[0], 404)
        self.assertEqual(self.call("/documents/%s" % doc, token=self.ben, method="DELETE")[0], 404)
        self.assertEqual(self.call("/documents/%s" % doc, token=self.ada, method="DELETE")[0], 200)

    def test_medication_course_withdrawal_and_edit(self):
        goat = self.env.ref("kach_vet.species_goat")
        product = self.env["product.template"].create({
            "name": "Test product", "kach_vet_is_vet_product": True, "kach_vet_species_ids": [(6, 0, goat.ids)],
            "kach_vet_withdrawal_meat_days": 7, "kach_vet_state": "approved"})
        animal = self.add(name="Nanny", species_id=goat.id)[1]["data"]["id"]
        status, payload = self.call("/animals/%s/events" % animal, {
            "type": "medication", "product_id": product.id, "frequency": "daily", "duration_days": 3, "remind_doses": True}, self.ada)
        self.assertEqual(status, 201, payload)
        event = payload["data"]
        day = today()
        self.assertEqual(event["withdrawal_end_date"], fields.Date.to_string(fields.Date.add(day, days=9)))
        reminders = self.env["kach_vet.reminder"].search([("record_id", "=", event["id"])])
        self.assertEqual(len(reminders), 3)
        status, payload = self.call("/events/%s" % event["id"], {"product": "Other", "duration_days": 1}, self.ada, "PATCH")
        self.assertEqual(payload["data"]["withdrawal_end_date"], None)
        self.assertEqual(self.call("/animals/%s" % animal, token=self.ada)[1]["data"]["check_label"], True)
        self.call("/events/%s" % event["id"], token=self.ada, method="DELETE")
        self.assertEqual(set(reminders.mapped("state")), {"cancelled"})

