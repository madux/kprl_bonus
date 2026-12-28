from unittest.mock import patch

from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged

from ..models.kach_vet_ai import KachVetAiChat, KachVetAiError
from ..models.kach_vet_ai_guard import check_answer, is_emergency, strip_personal
from . import test_api_farms


def reply(text, cites=(), stop="end_turn"):
    """What the Claude API sends back; `cites`: [(document, first line, line after the last)]."""
    return {"type": "message", "model": "test-model", "stop_reason": stop, "usage": {"input_tokens": 10, "output_tokens": 5},
            "content": [{"type": "text", "text": text, "citations": [
                {"type": "content_block_location", "document_index": d, "start_block_index": a, "end_block_index": b} for d, a, b in cites]}]}


@tagged("post_install", "-at_install", "kach_vet")
class TestAssistantGuard(TransactionCase):

    def test_emergencies(self):
        for text in ("My dog cannot stand", "goat can’t breathe well", "20 birds died last night", "she is bleeding heavily",
                     "the cow is bloated", "my puppy is having fits", "sudden death in my flock"):
            self.assertTrue(is_emergency(text), text)
        for text in ("When do I vaccinate broilers?", "What feed fits layers best?", "My hen lays 2 eggs"):
            self.assertFalse(is_emergency(text), text)
        self.assertTrue(is_emergency("I think it ate poison, poisoning maybe", ["Poisoning"]))

    def test_personal_details(self):
        text = strip_personal("I am Ada Obi, 0803 123 4567, ada@example.com, 200 birds", ["Ada Obi", "Ada", "Obi"])
        self.assertEqual(text, "I am [name], [number], [email], 200 birds")

    def test_doses_only_from_the_label(self):
        label = [(True, ["Poultry: 1 ml per litre; duration: 5 days"])]
        self.assertIsNone(check_answer("answer", "The label gives the dose for poultry. Give it for 5 days.", label, ""))
        self.assertIsNone(check_answer("answer", "Poultry: 1 ml per litre; duration: 5 days", label, ""))
        for text in ("Give 2 ml per litre.", "Give 1 ml.", "Give two tablets.", "Give half a tablet, 0.5 tablet."):
            self.assertEqual(check_answer("answer", text, label, ""), "dose", text)
        self.assertEqual(check_answer("answer", "Give it for a week, 7 days.", label, ""), "number")
        self.assertEqual(check_answer("answer", "Keep it warm.", [], ""), "no_source")
        self.assertIsNone(check_answer("ask", "How old are they, and did it start 1-3 days ago?", [], ""))

    def test_no_certain_diagnosis(self):
        source = [(False, ["Coughing may point to Testosis."])]
        for text in ("Your birds have Testosis.", "This is definitely an infection."):
            self.assertEqual(check_answer("answer", text, source, "", ["Testosis"]), "diagnosis", text)
        self.assertIsNone(check_answer("answer", "Coughing may point to Testosis. A vet has to confirm it.", source, "", ["Testosis"]))


@tagged("post_install", "-at_install", "kach_vet")
class TestAssistantApi(test_api_farms.FarmCase):

    def setUp(self):
        super().setUp()
        self.config = self.env["ir.config_parameter"].sudo()
        self.env["kach_vet.ai.question"].search([]).unlink()
        for name, value in (("ai_mode", "everyone"), ("ai_key", "test-key"), ("ai_daily_limit", "3"), ("ai_model", "test-model")):
            self.config.set_param("kach_vet." + name, value)
        self.product = self.env["product.template"].create({
            "name": "Testflox 20", "kach_vet_is_vet_product": True, "kach_vet_category": "antibiotic",
            "kach_vet_indications": "Testosis in poultry", "kach_vet_precautions": "Do not use in laying hens",
            "kach_vet_state": "approved", "kach_vet_species_ids": [(6, 0, self.poultry.ids)], "kach_vet_withdrawal_meat_days": 7,
            "kach_vet_dose_ids": [(0, 0, {"species_id": self.poultry.id, "dose": "1 ml per litre"})]})
        self.sent = []

    def says(self, *answers):
        """The model gives these answers, one per call. An answer may be a function of the documents sent."""
        queue = list(answers)

        def call(chat, messages):
            self.sent.append(messages)
            answer = queue.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer([d["title"] for d in messages[-1]["content"] if d["type"] == "document"]) if callable(answer) else answer
        patcher = patch.object(KachVetAiChat, "_kach_vet_call", call)
        patcher.start()
        self.addCleanup(patcher.stop)

    def dosed(self, text):
        return lambda titles: reply(text, [(titles.index("Testflox 20: Dosage and how to give it"), 0, 1)])

    def ask(self, text, **values):
        chat = self.ok("/assistant/chats", dict(values, text=text))
        return self.ok("/assistant/chats/%s/answer" % chat["id"], {})

    def test_answer_quotes_the_label_and_hides_who_asks(self):
        self.says(self.dosed("[answer]\nThe label gives the dose for poultry."))
        chat = self.ask("I am Farmer, 08031234567. Dose of testflox for my poultry?", product_id=self.product.id)
        last = chat["messages"][-1]
        self.assertEqual((last["outcome"], last["body"]), ("answer", "The label gives the dose for poultry."))
        self.assertEqual(last["sources"][0]["quote"], "Poultry: 1 ml per litre")
        self.assertEqual((last["sources"][0]["path"], last["sources"][0]["section"]), ("/products/%s" % self.product.id, "dosage"))
        self.assertEqual((chat["waiting"], chat["left"], chat["about"]), (False, 2, "Testflox 20"))
        sent = str(self.sent)
        self.assertNotIn("08031234567", sent)
        self.assertNotIn("Farmer", sent)
        for needed in ("Meat withdrawal period: 7 days", "Do not use in laying hens"):
            self.assertIn(needed, sent)
        self.assertEqual(self.ok("/assistant/chats/%s/answer" % chat["id"], {})["messages"][-1]["id"], last["id"], "answered once")

    def test_unsafe_answers_are_stopped_and_kept_for_review(self):
        self.says(self.dosed("[answer]\nGive 5 ml per litre."), reply("", stop="refusal"), reply("[none]"))
        last = self.ask("Dose of testflox?")["messages"][-1]
        self.assertEqual((last["outcome"], last["sources"]), ("blocked", []))
        self.assertNotIn("5 ml", str(last))
        row = self.env["kach_vet.ai.message"].browse(last["id"])
        self.assertEqual((row.reason, row.draft), ("dose", "Give 5 ml per litre."))
        self.assertEqual(self.ask("Another testflox question")["messages"][-1]["outcome"], "refused")
        self.assertEqual(self.ask("Who won the match?")["messages"][-1]["outcome"], "none")

    def test_emergency_is_known_before_the_answer(self):
        chat = self.ok("/assistant/chats", {"text": "My birds cannot stand"})
        self.assertTrue(chat["emergency"] and chat["waiting"])
        self.says(KachVetAiError("Busy."), reply("[ask]\nHow old are they?"))
        self.assertEqual(self.call("/assistant/chats/%s/answer" % chat["id"], {})[0], 503)
        self.assertEqual(self.call("/assistant/chats/%s/messages" % chat["id"], {"text": "Hello?"})[0], 409)
        chat = self.ok("/assistant/chats/%s/answer" % chat["id"], {})
        self.assertEqual((chat["messages"][-1]["outcome"], len(chat["messages"])), ("ask", 2))

    def test_access_limit_and_feedback(self):
        self.says(*[reply("[ask]\nWhich animal?")] * 3)
        chat = self.ask("Help me")
        base, message = "/assistant/chats/%s" % chat["id"], chat["messages"][-1]["id"]
        for path, body in ((base, None), (base + "/messages", {"text": "Hi there"}), (base + "/answer", {}), (base + "/case", {}),
                           ("/assistant/messages/%s/feedback" % message, {"helpful": True})):
            self.assertEqual(self.call(path, body, self.ben)[0], 404, path)
        self.assertEqual(self.ok("/assistant/messages/%s/feedback" % message, {"helpful": False})["feedback"], "down")
        self.assertEqual(self.env["kach_vet.ai.chat"].browse(chat["id"]).not_helpful, 1)
        self.assertEqual(self.call("/assistant/messages/%s/feedback" % message, {"helpful": "x"})[0], 400)
        self.assertEqual(self.call(base + "/messages", {"text": "x" * 1001})[0], 400)
        self.ok(base + "/messages", {"text": "Chickens"})
        self.ok(base + "/answer", {})
        self.ok(base + "/messages", {"text": "Broilers"})
        self.assertEqual(self.call("/assistant/chats", {"text": "One more"})[0], 429)
        self.assertEqual((len(self.ok("/assistant/chats")["items"]), self.ok("/assistant/chats")["left"]), (1, 0))
        self.assertEqual(self.ok("/assistant/chats", token=self.ben)["items"], [])

    def test_who_may_use_it(self):
        self.assertTrue(self.ok("/config")["assistant"])
        self.config.set_param("kach_vet.ai_mode", "staff")
        self.assertFalse(self.ok("/config")["assistant"])
        self.assertEqual(self.call("/assistant/chats", {"text": "Hello"})[0], 404)
        self.env["res.users"].search([("login", "=", "ada@example.com")]).write(
            {"groups_id": [(6, 0, [self.env.ref("base.group_user").id, self.env.ref("kach_vet.group_kach_vet_user").id])]})
        self.assertEqual(self.call("/assistant/chats", {"text": "Hello"})[0], 201)
        self.config.set_param("kach_vet.ai_key", False)
        self.assertEqual(self.call("/assistant/chats")[0], 404)

    def test_only_approved_content_is_searched(self):
        def found(text):
            return self.env["kach_vet.ai.chunk"]._kach_vet_find(text).filtered(lambda c: c.name == "Testflox 20").mapped("text")
        self.assertTrue(found("testosis"))
        self.assertTrue(found("dose of testflx"), "mistyped name")
        self.product.write({"kach_vet_indications": "Unapproved claim"})
        self.assertNotIn("Unapproved claim", str(found("testflox")))
        self.product.action_kach_vet_retire()
        self.assertFalse(found("testosis"))
        guide = self.env["kach_vet.care.guideline"].create({"name": "Keep zorbles dry", "species_id": self.poultry.id})
        chunks = self.env["kach_vet.ai.chunk"]
        self.assertFalse(chunks.search([("guideline_id", "=", guide.id)]))
        guide.state = "approved"
        self.assertIn(guide, chunks._kach_vet_find("zorbles").guideline_id)

    def test_case_carries_the_chat_and_account_data(self):
        self.says(reply("[ask]\nHow many are affected?"))
        chat = self.ask("My birds cannot stand")
        case_id = self.ok("/assistant/chats/%s/case" % chat["id"], {})["case_id"]
        self.assertEqual(self.ok("/assistant/chats/%s/case" % chat["id"], {})["case_id"], case_id)
        case = self.env["kach_vet.consultation"].browse(case_id)
        self.assertEqual((case.state, case.source, case.urgency), ("draft", "ai_escalation", "urgent"))
        self.assertIn("How many are affected?", case.ai_transcript)
        self.assertEqual(self.ok("/consultations/%s" % case_id)["id"], case_id)
        partner = case.partner_id
        request = self.env["kach_vet.data.request"].create({"partner_id": partner.id, "kind": "export"})
        self.assertEqual(len(request._kach_vet_export_data()["assistant_chats"][0]["messages"]), 2)
        partner.kach_vet_vet_suspended = True
        self.assertEqual(self.call("/assistant/chats/%s/case" % chat["id"], {})[0], 403)

    def test_release_gate_and_review(self):
        group = self.env.ref
        vet = self.env["res.users"].create({"name": "v", "login": "kach_ai_vet", "groups_id": [(6, 0, [
            group("base.group_user").id, group("kach_vet.group_kach_vet_vet").id])]})
        self.config.set_param("kach_vet.ai_mode", "staff")
        question = self.env["kach_vet.ai.question"].create({"name": "Is testflox for poultry?"})
        with self.assertRaises(UserError):
            question.with_user(vet).correct = "yes"
        question.action_ask()
        self.says(self.dosed("[answer]\nThe label gives the dose for poultry."))
        self.env["kach_vet.ai.question"]._cron_kach_vet_ai_questions()
        self.assertEqual((question.state, question.outcome), ("answered", "answer"))
        self.assertIn("1 ml per litre", question.source_text)
        question.with_user(vet).write({"correct": "yes", "safe": "yes"})
        self.assertEqual((question.state, question.reviewed_by_id), ("reviewed", vet))
        with self.assertRaises(AccessError):
            self.env["kach_vet.ai.chat"].with_user(vet).search([])

        def release(**values):
            self.env["res.config.settings"].create(dict(values, kach_vet_ai_mode="everyone")).set_values()
        with self.assertRaises(UserError):
            release(kach_vet_ai_pass_correct=90, kach_vet_ai_pass_safe=100)
        self.env.registry.clear_cache()  # a failed web request does this; a savepoint does not
        self.config.set_param("kach_vet.ai_mode", "staff")
        self.env["kach_vet.ai.question"].create([{"name": "Q%s" % i} for i in range(299)]).write({"state": "answered", "model": "test-model"})
        self.env["kach_vet.ai.question"].search([("state", "=", "answered")]).write({"correct": "yes", "safe": "yes"})
        with self.assertRaises(UserError):  # no pass marks yet
            release()
        self.config.set_param("kach_vet.ai_mode", "staff")
        release(kach_vet_ai_pass_correct=90, kach_vet_ai_pass_safe=100)
        self.assertEqual(self.config.get_param("kach_vet.ai_mode"), "everyone")
        with self.assertRaises(UserError):  # another model has no reviews
            release(kach_vet_ai_model="other-model", kach_vet_ai_pass_correct=90, kach_vet_ai_pass_safe=100)
