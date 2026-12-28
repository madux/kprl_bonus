from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "kach_vet")
class TestBackOffice(TransactionCase):

    def staff(self, login, group):
        return self.env["res.users"].with_context(no_reset_password=True).create({
            "name": login, "login": login, "groups_id": [Command.set([self.env.ref("base.group_user").id,
                                                                      self.env.ref("kach_vet.%s" % group).id])]})

    def customer(self, name, **values):
        user = self.env["res.users"].with_context(no_reset_password=True).create({
            "name": name, "login": "%s@example.com" % name.lower(), "groups_id": [Command.set([self.env.ref("base.group_portal").id])]})
        user.partner_id.write(dict({"kach_vet_type": "farmer"}, **values))
        return user.partner_id

    def consent(self, partner, granted):
        self.env["kach_vet.consent"].create({"partner_id": partner.id, "consent_type": "marketing", "granted": granted})

    def test_sales_rep_sees_only_their_customers_who_agreed(self):
        rep = self.staff("rep_one", "group_kach_vet_sales")
        employee = self.env["hr.employee"].create({"name": "Rep One", "user_id": rep.id})
        mine = self.customer("Mine", kach_vet_rep_id=employee.id)
        silent = self.customer("Silent", kach_vet_rep_id=employee.id)
        other = self.customer("Other")
        for partner in (mine, other):
            self.consent(partner, True)
        animals = self.env["kach_vet.animal"].create(
            [{"name": p.name, "partner_id": p.id, "species_id": self.env.ref("kach_vet.species_poultry").id}
             for p in (mine, silent, other)])
        Partner = self.env["res.partner"].with_user(rep)
        self.assertEqual(Partner.search([("id", "in", (mine + silent + other).ids)]), mine)
        self.assertEqual(self.env["kach_vet.animal"].with_user(rep).search([("id", "in", animals.ids)]), animals[0])
        self.assertTrue(Partner.search([("id", "=", self.env.company.partner_id.id)]), "ordinary contacts stay visible")
        self.assertFalse(self.env["kach_vet.consultation"].with_user(rep).search([]))
        with self.assertRaises(AccessError):
            silent.with_user(rep).read(["name"])
        self.consent(mine, False)
        self.assertFalse(Partner.search([("id", "=", mine.id)]), "withdrawing consent hides them again")
        manager = self.staff("boss", "group_kach_vet_manager")
        manager.groups_id = [Command.link(self.env.ref("kach_vet.group_kach_vet_sales").id)]
        self.assertEqual(len(self.env["res.partner"].with_user(manager).search([("id", "in", (mine + silent + other).ids)])), 3)

    def test_broadcast_needs_a_manager_and_consent(self):
        editor, manager = self.staff("writer", "group_kach_vet_editor"), self.staff("lead", "group_kach_vet_manager")
        yes, no = self.customer("Yes"), self.customer("No")
        self.consent(yes, True)
        poultry = self.env.ref("kach_vet.species_poultry")
        (yes + no).write({"kach_vet_species_ids": [Command.set(poultry.ids)]})
        broadcast = self.env["kach_vet.broadcast"].with_user(editor).create(
            {"name": "Vaccine week", "message": "Test message", "species_ids": [Command.set(poultry.ids)], "state": "approved"})
        self.assertEqual((broadcast.state, broadcast.reach), ("draft", 1))
        with self.assertRaises(UserError):
            broadcast.write({"state": "approved"})
        broadcast.action_submit()
        with self.assertRaises(AccessError):
            broadcast.action_approve()
        with self.assertRaises(UserError):
            broadcast.write({"message": "changed after review"})
        broadcast.with_user(manager).action_approve()
        self.env["kach_vet.broadcast"]._cron_kach_vet_broadcasts()
        self.assertEqual((broadcast.state, broadcast.sent_count), ("sent", 1))
        got = self.env["mail.notification"].search([("mail_message_id.kach_vet_kind", "=", "product")])
        self.assertEqual(got.res_partner_id, yes)

    def test_species_filter_report_and_settings(self):
        partner = self.customer("Keeper")
        self.env["kach_vet.animal"].create(
            {"name": "A", "partner_id": partner.id, "species_id": self.env.ref("kach_vet.species_poultry").id})
        found = self.env["res.partner"].search([("kach_vet_species_search", "ilike", "poultry"), ("id", "=", partner.id)])
        self.assertEqual(found, partner)
        data = self.env["kach_vet.dashboard"].kach_vet_dashboard(full=True)
        self.assertIn("weekly_active", data["service"])
        settings = self.env["res.config.settings"].create({"kach_vet_sms_quota": 25, "kach_vet_support_phone": "0803"})
        settings.execute()
        params = self.env["ir.config_parameter"].sudo()
        self.assertEqual((params.get_param("kach_vet.sms_monthly_quota"), params.get_param("kach_vet.support_phone")), ("25", "0803"))
