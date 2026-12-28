from datetime import date, datetime, timedelta

from odoo.exceptions import UserError
from odoo.tests import tagged

from .test_api_farms import FarmCase, today


@tagged("post_install", "-at_install", "kach_vet")
class TestRemindersApi(FarmCase):

    def reminder(self, **values):
        body = dict({"type": "vaccination", "name": "Test dose", "date": str(today() + timedelta(days=5)),
                     "time": "07:00", "remind_at_time": True, "remind_1d": True}, **values)
        return self.ok("/reminders", body, self.ada)

    def partner(self, email="ada@example.com"):
        return self.env["res.users"].search([("login", "=", email)]).partner_id

    def record(self, reminder):
        record = self.env["kach_vet.reminder"].browse(reminder["id"])
        record.invalidate_recordset()
        return record

    def titles(self, token):
        return [i["title"] for i in self.ok("/notifications", token=token)["items"]]

    def test_missing_daily_records(self):
        Unit, unit = self.env["kach_vet.unit"], self.env["kach_vet.unit"].browse(self.unit["id"])
        self.env["kach_vet.preference"].search([]).unlink()
        for email in ("ada@example.com", "ben@example.com"):
            self.partner(email)._kach_vet_preference(create=True).quiet_on = False
        self.env["kach_vet.farm.member"].create({"farm_id": self.farm["id"], "partner_id": self.partner("ben@example.com").id,
                                                 "phone": "08031234568", "role": "manager", "state": "active"})
        Record = self.env["kach_vet.farm.record"]
        last = Record.create({"unit_id": unit.id, "date": today() - timedelta(days=2)})
        Unit._kach_vet_missing_records()
        self.assertEqual(self.titles(self.ada), [], "only one whole day has passed")
        last.date = today() - timedelta(days=3)
        Unit._kach_vet_missing_records()
        Unit._kach_vet_missing_records()
        title = "Pen A: no daily record since %s" % last.date.strftime("%a %d %b")
        self.assertEqual((self.titles(self.ada), self.titles(self.ben)), ([title], [title]), "once, to the owner and the manager")
        self.assertEqual(self.ok("/notifications", token=self.ada)["items"][0]["link"], "/units/%s" % unit.id)
        # a new gap is told again; two flocks make one alert; the switch is respected
        other = Unit.create({"name": "Pen B", "farm_id": self.farm["id"], "species_id": self.poultry.id, "initial_count": 5})
        self.env.cr.execute("UPDATE kach_vet_unit SET create_date = create_date - interval '9 days' WHERE id = %s", [other.id])
        other.invalidate_recordset()
        unit.missing_told_for = today() - timedelta(days=30)
        self.ok("/me/preferences", {"extras": {"missing_record": False}}, self.ben, method="PATCH")
        Unit._kach_vet_missing_records()
        self.assertEqual(self.titles(self.ada)[0], "Ada Farm: daily records are missing")
        self.assertEqual(self.titles(self.ben), [title])

    def test_season_advice_waits_for_approval(self):
        month = today().month
        season = self.env["kach_vet.season"].create({"name": "Test Season", "from_month": str(month), "to_month": str(month)})
        group = lambda name: self.env.ref("kach_vet.%s" % name).id
        staff = [self.env["res.users"].create({"name": n, "login": n, "groups_id": [(6, 0, [
            self.env.ref("base.group_user").id, group("group_kach_vet_approver"), group("group_kach_vet_editor")])]}) for n in ("adv_one", "adv_two")]
        Advice = self.env["kach_vet.season.advice"]
        advice = Advice.with_user(staff[0]).create({
            "name": "Test advice", "message": "Test only.", "season_id": season.id, "state": "approved",
            "species_ids": [(6, 0, self.poultry.ids)], "purpose": "broiler"})
        self.assertEqual(advice.state, "draft", "cannot be created approved")
        self.assertIn(self.partner(), advice._kach_vet_audience())
        self.assertNotIn(self.partner("ben@example.com"), advice._kach_vet_audience())
        Advice._kach_vet_send_due()
        self.assertEqual(self.titles(self.ada), [])
        for step in (advice.action_approve, lambda: advice.write({"state": "approved"})):
            with self.assertRaises(UserError):
                step()
        advice.with_user(staff[1]).action_approve()
        Advice._kach_vet_send_due()
        Advice._kach_vet_send_due()
        self.assertEqual((self.titles(self.ada), self.titles(self.ben)), (["Test advice"], []))
        self.assertIn("because you keep: Broilers", self.ok("/notifications", token=self.ada)["items"][0]["body"])
        # recording the real dates later does not send it twice; a change needs a new approval
        season.period_ids = [(0, 0, {"name": "x", "date_start": today(), "date_end": today()})]
        advice.with_user(staff[0]).write({"message": "Changed."})
        self.assertEqual(advice.state, "draft")
        advice.with_user(staff[1]).action_approve()
        Advice._kach_vet_send_due()
        self.assertEqual(len(self.titles(self.ada)), 1)
        advice.sudo().sent_on = today() - timedelta(days=340)
        Advice._kach_vet_send_due()
        self.assertEqual(len(self.titles(self.ada)), 2, "next year's season")

    def test_delivery_inbox_and_read_state(self):
        made = self.reminder()
        record = self.record(made)
        self.assertEqual(record.next_notify_at, record.due_at - timedelta(days=1))
        record.write({"due_date": today() - timedelta(days=1)})
        self.env["kach_vet.reminder"]._cron_kach_vet_reminders()
        self.assertEqual(record.state, "sent")
        self.assertFalse(record.next_notify_at, "nothing left to send")
        self.assertEqual(self.ok("/notifications/unread-count", token=self.ada)["count"], 1)
        item = self.ok("/notifications", token=self.ada)["items"][0]
        self.assertEqual(item["link"], "/reminders/%s" % record.id)
        self.assertEqual(self.ok("/notifications", token=self.ben)["items"], [])
        self.ok("/notifications/read", {"ids": [item["id"]]}, self.ben)
        self.assertEqual(self.ok("/notifications/unread-count", token=self.ada)["count"], 1, "others cannot mark it")
        self.ok("/notifications/read", {"all": True}, self.ada)
        self.assertEqual(self.ok("/notifications/unread-count", token=self.ada)["count"], 0)

    def test_quiet_hours_and_night_medication(self):
        vaccine = self.record(self.reminder(time="02:00", remind_1d=False))
        self.assertEqual(vaccine.next_notify_at.hour, 5, "06:00 in Lagos")
        dose = self.record(self.reminder(type="medication", time="02:00", remind_1d=False))
        self.assertEqual(dose.next_notify_at, dose.due_at)

    def test_monthly_repeat_keeps_to_month_end(self):
        record = self.env["kach_vet.reminder"].create({
            "name": "Month end", "due_date": "2027-01-31", "repeat": "monthly", "partner_id": self.partner().id})
        second = record._kach_vet_complete("done")
        self.assertEqual(str(second.due_date), "2027-02-28")
        self.assertEqual(str(second._kach_vet_complete("skipped").due_date), "2027-03-31")

    def test_done_saves_history_and_repeats_a_set_number_of_times(self):
        animal = self.ok("/animals", {"name": "Bingo", "species_id": self.env.ref("kach_vet.species_dog").id}, self.ada)
        made = self.reminder(animal_id=animal["id"], repeat="weekly", repeat_times=2)
        done = self.ok("/reminders/%s/done" % made["id"], {"save_history": True}, self.ada)
        self.assertEqual(done["next_date"], str(today() + timedelta(days=12)))
        self.assertEqual(self.record(made).done_record_id.record_type, "vaccination")
        upcoming = self.ok("/reminders", token=self.ada)["items"]
        self.assertEqual(len(upcoming), 1)
        last = self.ok("/reminders/%s/done" % upcoming[0]["id"], {}, self.ada)
        self.assertIsNone(last["next_date"])

    def test_strangers_and_stale_edits_are_refused(self):
        made = self.reminder()
        for path, body, method in (("/reminders/%s", None, "GET"), ("/reminders/%s/done", {}, "POST"), ("/reminders/%s", None, "DELETE")):
            self.assertEqual(self.call(path % made["id"], body, self.ben, method)[0], 404)
        self.assertEqual(self.call("/reminders", {"type": "other", "name": "x", "date": str(today()),
                                                  "unit_id": self.unit["id"]}, self.ben)[0], 404)
        status, payload = self.call("/reminders/%s" % made["id"], {"updated": "2000-01-01 00:00:00", "type": "other",
                                    "name": "Changed", "date": made["date"]}, self.ada, "PATCH")
        self.assertEqual(status, 409, payload)

    def test_snooze_moves_the_date(self):
        made = self.reminder()
        after = self.ok("/reminders/%s/snooze" % made["id"], {"option": "3days"}, self.ada)["reminder"]
        self.assertEqual(after["date"], str((datetime.utcnow() + timedelta(hours=1)).date() + timedelta(days=3)))

    def test_many_on_one_day_group_per_unit_and_sms_is_capped(self):
        partner = self.partner()
        rows = self.env["kach_vet.reminder"].create([{
            "name": "Task %s" % i, "due_date": today() - timedelta(days=1), "partner_id": partner.id,
            "unit_id": self.unit["id"]} for i in range(3)])
        rows._kach_vet_notify()
        items = self.ok("/notifications", token=self.ada)["items"]
        self.assertEqual([i["title"] for i in items], ["Pen A: 3 tasks due"])
        self.env["ir.config_parameter"].set_param("kach_vet.sms_monthly_quota", 0)
        self.assertFalse(partner._kach_vet_sms("over the allowance"))
