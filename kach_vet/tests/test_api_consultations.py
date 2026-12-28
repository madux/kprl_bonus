from datetime import datetime, timedelta

from odoo.exceptions import UserError
from odoo.tests import tagged

from .test_api_farms import FarmCase


@tagged("post_install", "-at_install", "kach_vet")
class TestConsultationsApi(FarmCase):

    def draft(self, **extra):
        values = dict({"subject_kind": "unit", "subject_id": self.unit["id"], "category": "sick",
                       "subject": "Test birds unwell", "description": "Test description of the problem."}, **extra)
        return self.ok("/consultations", values, self.ada)["id"]

    def submitted(self, share=False, **extra):
        case_id = self.draft(**extra)
        self.ok("/consultations/%s/submit" % case_id, {"consent_history": share}, self.ada)
        return self.env["kach_vet.consultation"].browse(case_id)

    def vet(self):
        user = self.env["res.users"].create({"name": "Test Vet", "login": "kach_test_vet", "groups_id": [(6, 0, [
            self.env.ref("base.group_user").id, self.env.ref("kach_vet.group_kach_vet_vet").id])]})
        self.env["hr.employee"].create({"name": "Test Vet", "user_id": user.id, "kach_vet_is_vet": True})
        return user

    def test_draft_submit_and_privacy(self):
        case_id = self.draft()
        path = "/consultations/%s" % case_id
        self.assertEqual(self.call(path, token=self.ben)[0], 404)
        self.assertEqual(self.call(path + "/submit", {}, self.ben)[0], 404)
        data = self.ok(path + "/submit", {"consent_history": True}, self.ada)
        self.assertEqual((data["state"], data["urgency"], data["consent_history"]), ("submitted", "routine", True))
        self.assertTrue(data["reference"].startswith("KC-C-"))
        self.assertEqual(self.call(path, {"subject": "x"}, self.ada, "PATCH")[0], 409, "no edits after sending")
        self.assertEqual(len(self.ok("/consultations", token=self.ada)["items"]), 1)
        self.assertEqual(self.ok("/consultations", token=self.ben)["items"], [])

    def test_emergency_symptom_makes_it_urgent(self):
        symptom = self.env.ref("kach_vet.symptom_breathing")
        case = self.submitted(symptom_ids=[symptom.id])
        self.assertEqual(case.urgency, "urgent")
        self.assertAlmostEqual((case.sla_due_at - case.submitted_on).total_seconds(), 3600, delta=5)

    def test_working_hours(self):
        Case = self.env["kach_vet.consultation"]
        saturday_evening = datetime(2027, 1, 2, 18, 0)  # 19:00 in Lagos
        self.assertEqual(Case._kach_vet_due("soon", saturday_evening), datetime(2027, 1, 4, 11, 0))
        self.assertEqual(Case._kach_vet_next_open(saturday_evening), datetime(2027, 1, 4, 7, 0))

    def test_conversation_and_resolve(self):
        case = self.submitted()
        vet = self.vet()
        as_vet = case.with_user(vet)
        as_vet.action_take()
        as_vet.reply_text = "Please send a photo."
        as_vet.action_send_reply()
        self.assertEqual(case.state, "in_progress")
        as_vet.reply_text = "Staff only note."
        as_vet.action_add_note()
        as_vet.action_wait()
        path = "/consultations/%s" % case.id
        self.ok(path + "/messages", {"body": "Here it is.", "client_uuid": "abc"}, self.ada)
        self.ok(path + "/messages", {"body": "Here it is.", "client_uuid": "abc"}, self.ada)  # a retry
        self.assertEqual(case.state, "in_progress")
        bodies = [m["body"] for m in self.ok(path, token=self.ada)["messages"]]
        self.assertEqual(bodies.count("Here it is."), 1)
        self.assertNotIn("Staff only note.", bodies)
        as_vet.web_read({"message_ids": {}})
        self.assertTrue(self.ok(path, token=self.ada)["messages"][-1]["read"])
        self.assertTrue(self.env["kach_vet.audit"].search([("res_id", "=", case.id), ("user_id", "=", vet.id)]))
        with self.assertRaises(UserError):
            as_vet.action_resolve()
        as_vet.write({"outcome_summary": "Test outcome summary that is long enough.", "outcome_category": "advice"})
        as_vet.action_resolve()
        self.assertEqual(case.record_id.unit_id.id, self.unit["id"])
        self.assertEqual(self.call(path + "/messages", {"body": "late"}, self.ada)[0], 409)
        self.assertEqual(self.ok(path + "/reopen", {}, self.ada)["state"], "in_progress")
        as_vet.action_resolve()
        data = self.ok(path + "/rating", {"rating": 5}, self.ada)
        self.assertEqual((data["state"], data["rating"]), ("closed", 5))

    def test_timers(self):
        Case = self.env["kach_vet.consultation"]
        late = self.submitted()
        late.write({"sla_due_at": late.submitted_on - timedelta(hours=1)})
        silent = self.submitted()
        silent.write({"state": "awaiting", "awaiting_since": silent.submitted_on - timedelta(hours=73)})
        Case._cron_kach_vet_cases()
        self.assertTrue(late.apology_on)
        self.assertEqual((silent.state, silent.outcome_category), ("resolved", "no_reply"))
        silent.resolved_on -= timedelta(days=8)
        Case._cron_kach_vet_cases()
        self.assertEqual(silent.state, "closed")

    def test_files_are_checked_and_private(self):
        case_id = self.draft()

        def send(name, raw, token):
            return self.opener.post(self.base_url() + "/api/v1/consultations/%s/files" % case_id, timeout=30,
                                    headers={"Authorization": "Bearer " + token, "X-KachVet-Client": "test"},
                                    files={"file": (name, raw)})

        self.assertEqual(send("a.png", b"not an image", self.ada).status_code, 415)
        self.assertEqual(send("a.png", b"\x89PNG\r\n\x1a\nxxxx", self.ben).status_code, 404)
        self.assertEqual(send("a.mp4", b"\x00\x00\x00\x18ftypmp42", self.ada).json()["data"]["mimetype"], "video/mp4")
