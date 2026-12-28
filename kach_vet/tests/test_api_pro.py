from datetime import timedelta

from odoo import fields
from odoo.tests import tagged

from .test_api_farms import FarmCase, today

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


@tagged("post_install", "-at_install", "kach_vet")
class TestProApi(FarmCase):

    def setUp(self):
        super().setUp()
        self.vera, self.vera_token = self.professional("Vera")
        self.victor, self.victor_token = self.professional("Victor")
        self.boss, self.boss_token = self.professional("Boss", "kach_vet.group_kach_vet_manager")

    def professional(self, name, group="kach_vet.group_kach_vet_vet"):
        user = self.env["res.users"].create({
            "name": "Test %s" % name, "login": "kach_test_%s" % name.lower(), "email": "%s@example.com" % name.lower(),
            "groups_id": [(6, 0, [self.env.ref("base.group_user").id, self.env.ref(group).id])]})
        self.env["hr.employee"].create({"name": "Test %s" % name, "user_id": user.id, "kach_vet_is_vet": True})
        return user, self.env["kach_vet.device"].sudo().issue_token(user, {"platform": "android", "name": "Test"})

    def case(self, share=True, **extra):
        values = dict({"subject_kind": "unit", "subject_id": self.unit["id"], "category": "sick",
                       "subject": "Test birds unwell", "description": "Test description of the problem."}, **extra)
        case_id = self.ok("/consultations", values, self.ada)["id"]
        self.ok("/consultations/%s/submit" % case_id, {"consent_history": share}, self.ada)
        return self.env["kach_vet.consultation"].browse(case_id)

    def upload(self, path, token, raw=PNG, name="photo.png"):
        response = self.opener.post(self.base_url() + "/api/v1" + path, files={"file": (name, raw)}, timeout=30,
                                    headers={"X-KachVet-Client": "test", "Authorization": "Bearer " + token})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["data"]

    def fetch(self, url, token):
        return self.opener.get(self.base_url() + url, headers={"Authorization": "Bearer " + token}, timeout=30).status_code

    def test_only_professionals(self):
        case = self.case()
        for path, body in (("/pro/summary", None), ("/pro/queue", None), ("/pro/options", None), ("/pro/cases/%s" % case.id, None),
                           ("/pro/cases/%s/claim" % case.id, {}), ("/pro/cases/%s/call" % case.id, {}),
                           ("/pro/cases/%s/messages" % case.id, {"body": "x"})):
            self.assertEqual(self.call(path, body, self.ada)[0], 404, path)
        self.assertFalse(self.ok("/me", token=self.ada)["user"]["pro"])
        self.assertTrue(self.ok("/me", token=self.vera_token)["user"]["pro"])
        self.vera.groups_id = [(6, 0, [self.env.ref("base.group_user").id, self.env.ref("kach_vet.group_kach_vet_user").id])]
        self.assertEqual(self.call("/pro/cases/%s" % case.id, token=self.vera_token)[0], 404, "support staff are not professionals")

    def test_queues_claim_and_handing_on(self):
        routine, urgent = self.case(), self.case(urgency_user="urgent")
        rows = self.ok("/pro/queue?queue=new", token=self.vera_token)["items"]
        ids = [r["id"] for r in rows]
        self.assertLess(ids.index(urgent.id), ids.index(routine.id), "urgent first")
        row = rows[ids.index(routine.id)]
        self.assertEqual((row["about"], row["sla"]), ("Pen A · 1,000 broilers", "ok"))
        path = "/pro/cases/%s" % routine.id
        self.assertEqual(self.call(path + "/messages", {"body": "Hello"}, self.vera_token)[0], 409, "claim first")
        self.ok(path + "/claim", {}, self.vera_token)
        self.assertEqual(self.call(path + "/claim", {}, self.victor_token)[0], 409, "already taken")
        self.assertEqual(self.call(path, token=self.victor_token)[0], 404, "another vet's case")
        self.assertIn(routine.id, [r["id"] for r in self.ok("/pro/queue?queue=mine", token=self.vera_token)["items"]])
        self.assertEqual(self.call("/pro/queue?queue=all", token=self.vera_token)[0], 404)
        self.assertIn(routine.id, [r["id"] for r in self.ok("/pro/queue?queue=all", token=self.boss_token)["items"]])
        victor = self.victor.employee_id.id
        self.assertEqual(self.call(path + "/assign", {"employee_id": victor}, self.vera_token)[0], 400, "a reason is needed")
        self.assertFalse(self.ok(path + "/assign", {"employee_id": victor, "reason": "Off duty"}, self.vera_token)["visible"])
        self.assertEqual(self.call(path, token=self.vera_token)[0], 404)
        note = self.ok(path, token=self.victor_token)["messages"][-1]
        self.assertTrue(note["internal"])
        self.assertIn("Off duty", note["body"])
        self.assertNotIn("Off duty", str(self.ok("/consultations/%s" % routine.id, token=self.ada)))

    def test_new_queue_follows_species(self):
        case = self.case()
        self.vera.employee_id.kach_vet_species_ids = self.env.ref("kach_vet.species_dog")
        self.assertNotIn(case.id, [r["id"] for r in self.ok("/pro/queue", token=self.vera_token)["items"]])
        self.vera.employee_id.kach_vet_species_ids = self.poultry
        self.assertIn(case.id, [r["id"] for r in self.ok("/pro/queue", token=self.vera_token)["items"]])

    def test_consent_and_audit(self):
        self.ok("/units/%s/records" % self.unit["id"], {"mortality": 3, "feed_kg": 10})
        earlier, shared, private = self.case(), self.case(), self.case(share=False)
        data = self.ok("/pro/cases/%s" % shared.id, token=self.vera_token)
        self.assertEqual(data["history"]["days"][0]["mortality"], 3)
        self.assertIn(earlier.id, [c["id"] for c in data["history"]["previous"]])
        self.assertEqual(data["customer_card"]["phone"].count("*"), 3)
        self.assertNotIn("8031234567", str(data))
        hidden = self.ok("/pro/cases/%s" % private.id, token=self.vera_token)["history"]
        self.assertEqual(set(hidden), {"shared", "about"})
        views = lambda: self.env["kach_vet.audit"].search_count(
            [("user_id", "=", self.vera.id), ("action", "=", "case_view"), ("res_id", "=", shared.id)])
        self.assertEqual(views(), 1)
        self.ok("/pro/cases/%s?poll=1" % shared.id, token=self.vera_token)
        self.assertEqual(views(), 1, "an open screen asking for news is not a new opening")
        self.ok("/pro/cases/%s" % shared.id, token=self.vera_token)
        self.assertEqual(views(), 2)
        self.assertIn("8031234567", self.ok("/pro/cases/%s/call" % shared.id, {}, self.vera_token)["phone"])
        self.assertTrue(self.env["kach_vet.audit"].search([("action", "=", "case_call"), ("res_id", "=", shared.id)]))

    def test_conversation_notes_and_files(self):
        case = self.case()
        path = "/pro/cases/%s" % case.id
        self.ok(path + "/claim", {}, self.vera_token)
        self.ok(path + "/messages", {"body": "Secret note", "internal": True}, self.vera_token)
        self.assertFalse(case.first_reply_on, "a note is not an answer")
        secret = self.upload(path + "/files", self.vera_token)
        self.assertEqual(self.fetch("/app/case-file/%s" % secret["id"], self.ada), 404, "not sent yet")
        self.assertEqual(self.fetch(secret["url"], self.vera_token), 200)
        self.ok(path + "/messages", {"internal": True, "attachment_ids": [secret["id"]]}, self.vera_token)
        photo = self.upload(path + "/files", self.vera_token)
        body = {"body": "Please send a photo", "wait": True, "attachment_ids": [photo["id"]], "client_uuid": "one"}
        self.assertEqual(self.ok(path + "/messages", body, self.vera_token)["state"], "awaiting")
        self.ok(path + "/messages", body, self.vera_token)  # a retry
        self.assertTrue(case.first_reply_on)
        theirs = self.ok("/consultations/%s" % case.id, token=self.ada)
        self.assertEqual([m["body"] for m in theirs["messages"]].count("Please send a photo"), 1)
        self.assertNotIn("Secret note", str(theirs))
        self.assertEqual(theirs["files"], [])
        self.assertEqual(self.fetch("/app/case-file/%s" % photo["id"], self.ada), 200)
        self.assertEqual(self.fetch("/app/case-file/%s" % secret["id"], self.ada), 404)
        self.assertEqual(self.fetch(photo["url"], self.victor_token), 404)
        self.assertEqual(self.fetch(photo["url"], self.ada), 404)

    def test_recommendation_makes_daily_reminders(self):
        case = self.case()
        path = "/pro/cases/%s" % case.id
        self.ok(path + "/claim", {}, self.vera_token)
        url = path + "/recommendation"
        self.assertEqual(self.call(url, {"dose": "Test dose"}, self.vera_token)[0], 400)
        self.assertEqual(self.call(url, {"instructions": "Test", "remind_days": 61}, self.vera_token)[0], 400)
        self.ok(url, {"instructions": "Test instruction", "dose": "Test dose", "duration": "3 days", "remind_days": 3}, self.vera_token)
        reminders = self.env["kach_vet.reminder"].search([("consultation_id", "=", case.id)], order="due_date")
        self.assertEqual(reminders.mapped("due_date"), [today() + timedelta(days=n) for n in (1, 2, 3)])
        self.assertEqual(set(reminders.mapped("reminder_type")), {"medication"})
        self.assertEqual(reminders.partner_id, case.partner_id)
        sent = self.ok("/consultations/%s" % case.id, token=self.ada)["messages"][-1]["recommendation"]
        self.assertEqual(sent[0]["dose"], "Test dose")

    def test_product_card_needs_a_published_product(self):
        case = self.case()
        path = "/pro/cases/%s" % case.id
        self.ok(path + "/claim", {}, self.vera_token)
        draft = self.env["product.template"].create({"name": "Test draft product", "kach_vet_is_vet_product": True})
        self.assertEqual(self.call(path + "/messages", {"product_id": draft.id}, self.vera_token)[0], 400)

    def test_urgency_escalate_flag_resolve(self):
        case = self.case()
        path = "/pro/cases/%s" % case.id
        self.ok(path + "/urgency", {"urgency": "urgent"}, self.vera_token)
        self.assertAlmostEqual((case.sla_due_at - case.submitted_on).total_seconds(), 3600, delta=5)
        self.ok(path + "/claim", {}, self.vera_token)
        told = lambda text: self.env["mail.notification"].search_count(
            [("res_partner_id", "=", self.boss.partner_id.id), ("mail_message_id.subject", "ilike", text)])
        self.assertEqual(self.call(path + "/escalate", {}, self.vera_token)[0], 400)
        self.ok(path + "/escalate", {"reason": "Test reason"}, self.vera_token)
        self.assertEqual(told("needs a senior"), 1)
        disease = self.env.ref("kach_vet.kach_vet_disease_avian_influenza")
        disease.checks = "Check one\nCheck two"
        data = self.ok(path + "/flag", {"disease_id": disease.id, "checks": ["Check two", "Invented"]}, self.vera_token)
        self.assertEqual(data["flag"]["disease"], "Avian influenza")
        self.assertIn("Check two", data["messages"][-1]["body"])
        self.assertNotIn("Invented", data["messages"][-1]["body"])
        self.assertEqual(told("Suspected Avian influenza"), 1)
        self.assertNotIn("influenza", str(self.ok("/consultations/%s" % case.id, token=self.ada)))
        self.assertEqual(self.call(path + "/resolve", {"summary": "Short", "category": "advice"}, self.vera_token)[0], 400)
        self.ok(path + "/resolve", {"summary": "Test outcome summary that is long enough.", "category": "advice"}, self.vera_token)
        self.assertIn(case.id, [r["id"] for r in self.ok("/pro/queue?queue=resolved", token=self.vera_token)["items"]])
        self.assertEqual(self.call(path + "/messages", {"body": "late"}, self.vera_token)[0], 409)

    def test_figures_and_links(self):
        before = self.ok("/pro/summary", token=self.vera_token)["kpis"]
        case = self.case()
        case.sla_due_at = fields.Datetime.now() - timedelta(minutes=5)
        now = self.ok("/pro/summary", token=self.vera_token)
        for key in ("open", "unassigned", "breaching"):
            self.assertEqual(now["kpis"][key], before[key] + 1, key)
        self.assertNotIn("all", now["counts"])
        self.ok("/pro/cases/%s/claim" % case.id, {}, self.vera_token)
        self.ok("/consultations/%s/messages" % case.id, {"body": "Any news?"}, self.ada)
        links = [n["link"] for n in self.ok("/notifications", token=self.vera_token)["items"]]
        self.assertIn("/pro/cases/%s" % case.id, links)
        self.ok("/pro/cases/%s/messages" % case.id, {"body": "Answer"}, self.vera_token)
        links = [n["link"] for n in self.ok("/notifications", token=self.ada)["items"]]
        self.assertIn("/vet/cases/%s" % case.id, links)

    def test_canned_reply_shortcut_is_tidied(self):
        reply = self.env["kach_vet.canned.reply"].create({"shortcut": "/Send Photo", "body": "Test"})
        self.assertEqual(reply.shortcut, "send-photo")
        self.assertIn("send-photo", [c["shortcut"] for c in self.ok("/pro/options", token=self.vera_token)["canned"]])
