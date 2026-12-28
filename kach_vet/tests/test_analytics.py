import json
from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import HttpCase, tagged


@tagged("post_install", "-at_install", "kach_vet")
class TestAnalyticsAudit(HttpCase):

    def user(self, login, group, **values):
        return self.env["res.users"].with_context(no_reset_password=True).create(dict({
            "name": login, "login": login, "password": "kachtest-%s" % login,
            "groups_id": [Command.set([self.env.ref(group).id])]}, **values))

    def customer(self):
        user = self.user("usage@example.com", "base.group_portal")
        user.partner_id.write({"kach_vet_type": "customer"})
        return user

    def vet(self):
        user = self.user("vet_audit", "base.group_user")
        user.groups_id = [Command.link(self.env.ref("kach_vet.group_kach_vet_vet").id)]
        self.env["hr.employee"].create({"name": "Vet Audit", "user_id": user.id, "kach_vet_is_vet": True})
        return user

    def setUp(self):
        super().setUp()
        self.env["kach_vet.rate"].sudo().search([]).unlink()

    def send(self, token, events):
        response = self.url_open("/api/v1/events", data=json.dumps({"events": events}), timeout=30,
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + token})
        return response.status_code, response.json()

    def log(self, action):
        return self.env["kach_vet.audit"].search([("action", "=", action)])

    def test_events_need_consent_and_a_clean_screen_name(self):
        user = self.customer()
        token = self.env["kach_vet.device"].sudo().issue_token(user, {"name": "Test", "platform": "android"})
        batch = [{"type": "screen_view", "screen": "/animals/:id"}, {"type": "screen_view", "screen": "/animals/42"},
                 {"type": "search"}, {"type": "app_open"}]
        self.assertEqual(self.send(token, batch)[1]["data"], {"accepted": 0})
        self.env["kach_vet.consent"].create({"partner_id": user.partner_id.id, "consent_type": "analytics", "granted": True})
        self.assertEqual(self.send(token, batch)[1]["data"], {"accepted": 2})
        rows = self.env["kach_vet.event"].search([("partner_id", "=", user.partner_id.id)])
        self.assertEqual(sorted(rows.mapped("event_type")), ["app_open", "screen_view"])
        self.assertEqual(self.send(token, [{}] * 51)[0], 400)

    def test_old_events_become_totals_without_the_customer(self):
        user = self.customer()
        Event = self.env["kach_vet.event"]
        old = Event.create([{"event_type": "screen_view", "screen": "/home", "partner_id": user.partner_id.id}] * 2)
        recent = Event.create({"event_type": "screen_view", "screen": "/home"})
        self.env.cr.execute("UPDATE kach_vet_event SET create_date = %s WHERE id IN %s",
                            (fields.Datetime.now() - timedelta(days=800), tuple(old.ids)))
        old.invalidate_recordset()
        Event._gc_events()
        self.assertFalse(old.exists())
        self.assertTrue(recent.exists())
        total = self.env["kach_vet.event.total"].search([("screen", "=", "/home")])
        self.assertEqual((total.count, total.event_type), (2, "screen_view"))

    def test_audit_is_append_only_and_kept_three_years(self):
        manager = self.user("audit_manager", "base.group_user")
        manager.groups_id = [Command.link(self.env.ref("kach_vet.group_kach_vet_manager").id)]
        Audit = self.env["kach_vet.audit"]
        Audit._kach_vet_log("login", manager, {"method": "test"})
        row = self.log("login")[:1]
        self.assertEqual(row.changes_text, "method: test")
        for action in (lambda: row.write({"action": "x"}), row.unlink,
                       lambda: row.with_user(manager).with_context(kach_vet_retention=True).unlink()):
            with self.assertRaises(UserError):
                action()
        Audit._gc_audit()
        self.assertTrue(row.exists())
        self.env.cr.execute("UPDATE kach_vet_audit SET create_date = %s WHERE id = %s",
                            (fields.Datetime.now() - timedelta(days=1200), row.id))
        Audit._gc_audit()
        self.assertFalse(row.exists())

    def test_vet_views_deletions_and_failed_sign_ins_are_logged(self):
        user, vet = self.customer(), self.vet()
        animal = self.env["kach_vet.animal"].create({
            "name": "Bingo", "partner_id": user.partner_id.id, "species_id": self.env.ref("kach_vet.species_poultry").id})
        seen = lambda: self.log("record_view").filtered(lambda r: r.res_model == animal._name and r.res_id == animal.id)
        animal.with_user(vet).web_read({"name": {}})
        self.assertFalse(seen(), "a list row is not a view of the record")
        lines = next(name for name, field in animal._fields.items() if field.type == "one2many")
        animal.with_user(vet).web_read({lines: {"fields": {}}})
        self.assertEqual(seen().user_id, vet)
        animal_id = animal.id
        animal.unlink()
        self.assertTrue(self.log("delete").filtered(lambda r: r.res_model == "kach_vet.animal" and r.res_id == animal_id))

        response = self.url_open("/api/v1/auth/login", data='{"email": "usage@example.com", "password": "wrong-one"}',
                                 headers={"Content-Type": "application/json", "X-KachVet-Client": "test"})
        self.assertEqual(response.status_code, 401)
        failed = self.log("login_failed").filtered(lambda r: r.res_id == user.id)
        self.assertEqual(failed.changes["login"], "usage@example.com")
