import re
from datetime import timedelta

from odoo import fields
from odoo.tests import tagged

from . import test_api_pro as pro  # the module: importing the class would run its tests again


@tagged("post_install", "-at_install", "kach_vet")
class TestCallApi(pro.TestProApi):
    # the professional's helpers, not its tests
    for _name in [n for n in dir(pro.TestProApi) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    def setUp(self):
        super().setUp()
        self.request = self.case()
        self.ok("/pro/cases/%s/claim" % self.request.id, {}, self.vera_token)

    def allow(self):
        return self.ok("/pro/cases/%s/calls" % self.request.id, {"enabled": True}, self.vera_token)

    def ring(self, token=None, kind="video", status=201):
        got, payload = self.call("/calls", {"kind": kind, "case_id": self.request.id}, token or self.vera_token)
        self.assertEqual(got, status, payload)
        return payload.get("data")

    def bus(self, kind, partner):
        self.env.cr.precommit.run()  # bus rows are written just before a commit
        rows = self.env["bus.bus"].sudo().search([], order="id desc", limit=60)
        return [r.message for r in rows if kind in r.message and '"res.partner",%s]' % partner.id in r.channel.replace(" ", "")]

    def lines(self):
        self.request.invalidate_recordset()
        return self.request.message_ids.filtered(lambda m: m.author_kind == "system").mapped("body")

    def test_the_professional_turns_calls_on(self):
        self.assertFalse(self.ok("/consultations/%s" % self.request.id, token=self.ada)["can_call"])
        self.ring(status=409)
        self.ring(self.ada, status=409)
        self.assertEqual(self.call("/pro/cases/%s/calls" % self.request.id, {"enabled": True}, self.victor_token)[0], 404)
        self.assertEqual(self.call("/pro/cases/%s/calls" % self.request.id, {"enabled": True}, self.boss_token)[0], 409, "not the boss's case")
        self.assertTrue(self.allow()["can_call"])
        self.assertTrue(self.ok("/consultations/%s" % self.request.id, token=self.ada)["can_call"])
        self.assertTrue(self.ok("/calls/current", token=self.ada)["expecting"])
        self.assertFalse(self.ok("/calls/current", token=self.ben)["expecting"])
        # the next professional decides for themselves
        self.ok("/pro/cases/%s/assign" % self.request.id, {"employee_id": self.victor.employee_id.id, "reason": "Test"}, self.vera_token)
        self.assertFalse(self.ok("/consultations/%s" % self.request.id, token=self.ada)["can_call"])

    def test_a_call_from_ring_to_end(self):
        self.allow()
        call = self.ring()
        self.assertEqual((call["state"], call["mine"], call["pro"]), ("ringing", True, True))
        url = "/calls/%s" % call["id"]
        ringing = self.ok("/calls/current", token=self.ada)["call"]
        self.assertEqual((ringing["id"], ringing["mine"], ringing["name"]), (call["id"], False, "Test Vera"))
        vera = self.ok(url + "/join", {}, self.vera_token)
        self.assertEqual((vera["call"]["state"], vera["call"]["peer"]), ("ringing", None))
        ada = self.ok(url + "/join", {}, self.ada)
        self.assertEqual((ada["call"]["state"], ada["call"]["peer"]), ("active", vera["session_id"]))
        # connection details go through Odoo's session to the other person only
        sent = self.ok(url + "/signal", {"session_id": ada["session_id"], "messages": ["test-offer"]}, self.ada)
        self.assertEqual(sent["peer"], vera["session_id"])
        self.assertTrue(any("test-offer" in m for m in self.bus("peer_notification", self.vera.partner_id)))
        self.assertEqual(self.call(url + "/signal", {"session_id": vera["session_id"], "messages": []}, self.ada)[0], 409, "not her session")
        self.assertEqual(self.call(url + "/signal", {"session_id": ada["session_id"], "messages": "x"}, self.ada)[0], 400)
        self.ok(url + "/ping", {"session_id": ada["session_id"], "camera": True}, self.ada)
        rec = self.env["kach_vet.call"].browse(call["id"])
        channel = rec.sudo().channel_id
        rec.answered_on = fields.Datetime.now() - timedelta(minutes=12)
        self.assertEqual(self.ok(url + "/end", {}, self.ada)["state"], "ended")
        rec.invalidate_recordset()
        self.assertAlmostEqual(rec.seconds, 720, delta=30)
        self.assertFalse(channel.exists(), "Odoo's channel goes with the call")
        self.assertIn("Video call · 12 min", self.lines())
        self.assertIsNone(self.ok("/calls/current", token=self.ada)["call"])
        self.assertEqual(self.call(url + "/join", {}, self.ada)[0], 409)

    def test_strangers_see_nothing(self):
        self.allow()
        self.ring(self.ben, status=404)
        self.ring(self.victor_token, status=404)
        url = "/calls/%s" % self.ring(self.ada)["id"]
        for token in (self.ben, self.victor_token, self.boss_token):
            self.assertEqual(self.call(url, token=token)[0], 404)
            for action in ("join", "signal", "ping", "end", "link"):
                self.assertEqual(self.call("%s/%s" % (url, action), {}, token)[0], 404, action)
        self.assertEqual(self.env["kach_vet.call"].with_user(self.victor).search_count([]), 0, "own calls only in the back office")
        self.assertEqual(self.env["kach_vet.call"].with_user(self.vera).search_count([]), 1)

    def test_missed_declined_and_busy(self):
        self.allow()
        call = self.ring(self.ada, "voice")
        self.assertEqual(self.ring()["id"], call["id"], "both calling at once is one call")
        self.ok("/calls/%s/end" % call["id"], {}, self.vera_token)
        self.assertIn("Voice call not answered", self.lines())
        rec = self.env["kach_vet.call"].browse(self.ring(self.ada)["id"])
        rec.started_on = fields.Datetime.now() - timedelta(minutes=2)
        self.env["kach_vet.call"]._cron_kach_vet_calls()
        self.assertEqual(rec.state, "missed")
        self.assertIn("Missed video call", self.lines())
        alert = self.env["mail.message"].sudo().search([("subject", "=like", "Missed video call%")], limit=1)
        self.assertEqual(alert.partner_ids, self.vera.partner_id)
        # Vera is talking to somebody else
        other = self.env["kach_vet.call"].create({"kind": "voice", "partner_id": self.boss.partner_id.id, "employee_id": self.vera.employee_id.id})
        self.assertEqual(self.call("/calls", {"kind": "voice", "case_id": self.request.id}, self.ada)[1]["error"]["code"], "busy")
        other.state = "ended"
        # both gone without hanging up
        rec = self.env["kach_vet.call"].browse(self.ring()["id"])
        self.ok("/calls/%s/join" % rec.id, {}, self.ada)
        rec.invalidate_recordset()
        self.assertEqual(rec.state, "active")
        rec.answered_on = fields.Datetime.now() - timedelta(minutes=10)
        rec.flush_recordset()
        self.env.cr.execute("UPDATE discuss_channel_rtc_session SET write_date = now() at time zone 'utc' - interval '5 minutes' WHERE channel_id = %s",
                            [rec.sudo().channel_id.id])
        self.env.invalidate_all()
        rec._kach_vet_refresh()
        self.assertEqual(rec.state, "ended")
        self.assertAlmostEqual(rec.seconds, 300, delta=30)

    def test_booked_video_call(self):
        now = fields.Datetime.now()
        slot = self.env["kach_vet.slot"].create({
            "employee_id": self.vera.employee_id.id, "start": now + timedelta(hours=1), "end": now + timedelta(hours=2), "video": True})
        booked = self.env["kach_vet.appointment"].create({"partner_id": self.request.partner_id.id, "slot_id": slot.id, "kind": "video"})
        path = "/appointments/%s" % booked.id
        self.assertFalse(self.ok(path, token=self.ada)["can_join"])
        self.assertEqual(self.call("/calls", {"kind": "video", "appointment_id": booked.id}, self.ada)[0], 409, "too early")
        slot.start = now + timedelta(minutes=5)
        self.assertTrue(self.ok(path, token=self.ada)["can_join"])
        row = next(a for a in self.ok("/pro/queue?queue=appointments", token=self.vera_token)["items"] if a["id"] == booked.id)
        self.assertTrue(row["can_join"])
        self.assertEqual(self.call("/calls", {"kind": "video", "appointment_id": booked.id}, self.ben)[0], 404)
        self.assertEqual(self.ok("/calls", {"kind": "video", "appointment_id": booked.id}, self.ada)["appointment_id"], booked.id)

    def test_the_phone_opens_a_call_in_its_browser(self):
        self.allow()
        call = self.ring()
        api = "/calls/%s" % call["id"]
        link = self.ok(api + "/link", {}, self.ada)["url"]
        path = re.sub(r"^https?://[^/]+", self.base_url(), link)
        browser = type(self.opener)(self.cr)
        browser.cookies.update({k: v for k, v in self.opener.cookies.items() if k != "session_id"})
        head = {"X-KachVet-Client": "test"}
        page = browser.get(path, allow_redirects=False, timeout=30)
        self.assertTrue(page.headers["Location"].endswith("/app/call/%s" % call["id"]))
        self.assertIn("dgid", browser.cookies)
        seen = browser.get(self.base_url() + "/api/v1" + api, headers=head, timeout=30)
        self.assertEqual((seen.status_code, seen.json()["data"]["pro"]), (200, False), seen.text)
        joined = browser.post(self.base_url() + "/api/v1%s/join" % api, json={}, headers=head, timeout=30)
        self.assertEqual((joined.status_code, joined.json()["data"]["call"]["state"]), (200, "active"), joined.text)
        # it opens this call and nothing else, once
        self.assertEqual(browser.get(self.base_url() + "/api/v1/consultations", headers=head, timeout=30).status_code, 401)
        self.assertEqual(browser.post(self.base_url() + "/api/v1%s/link" % api, json={}, headers=head, timeout=30).status_code, 401)
        second = type(self.opener)(self.cr)
        second.get(path, allow_redirects=False, timeout=30)
        self.assertNotIn("dgid", second.cookies)
        # joining in the app's place moves the call there
        self.ok(api + "/join", {}, self.ada)
        ping = browser.post(self.base_url() + "/api/v1%s/ping" % api, json={"session_id": joined.json()["data"]["session_id"]}, headers=head, timeout=30)
        self.assertEqual((ping.status_code, ping.json()["error"]["code"]), (409, "moved"))
        self.ok(api + "/end", {}, self.vera_token)
        self.assertEqual(browser.get(self.base_url() + "/api/v1" + api, headers=head, timeout=30).status_code, 404, "the guest is gone")
