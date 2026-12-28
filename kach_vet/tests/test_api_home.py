from datetime import date, datetime, timedelta

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tools.misc import hash_sign

from .test_api_farms import FarmCase, today


@tagged("post_install", "-at_install", "kach_vet")
class TestHomeApi(FarmCase):

    def product(self):
        return self.env["product.template"].create({
            "name": "Testflox 20", "kach_vet_is_vet_product": True, "kach_vet_category": "antibiotic",
            "kach_vet_indications": "Test use", "kach_vet_dosage": "Test dose", "kach_vet_state": "approved",
            "kach_vet_species_ids": [(6, 0, self.poultry.ids)], "kach_vet_withdrawal_egg_days": 5,
            "kach_vet_dose_ids": [(0, 0, {"species_id": self.poultry.id, "dose": "1 ml per litre"})]})

    def remind(self, days, name):
        partner = self.env["res.users"].search([("login", "=", "ada@example.com")]).partner_id
        return self.env["kach_vet.reminder"].create({
            "name": name, "partner_id": partner.id, "unit_id": self.unit["id"], "source": "user",
            "due_date": today() + timedelta(days=days)})

    def test_own_data_only(self):
        data = self.ok("/home", token=self.ada)
        self.assertEqual([u["name"] for u in data["units"]], ["Pen A"])
        self.assertFalse(data["units"][0]["logged_today"])
        other = self.ok("/home", token=self.ben)
        self.assertEqual((other["units"], other["pets"], other["cases"], other["due"]["total"], other["banner"]),
                         ([], [], [], 0, other["banner"]))
        self.assertEqual(other["banner"]["kind"], "email", "a new account has only its own address to confirm")

    def test_due_and_banner_order(self):
        for days, name in ((5, "c"), (-2, "a"), (0, "b"), (30, "later")):
            self.remind(days, name)
        data = self.ok("/home", token=self.ada)
        self.assertEqual([r["name"] for r in data["due"]["items"]], ["a", "b", "c"])
        self.assertEqual(data["due"]["total"], 4)
        self.assertEqual(data["banner"], {"kind": "overdue", "text": "1 care task is overdue", "path": "/reminders"})

    def test_withdrawal_banner(self):
        product = self.product()
        self.ok("/units/%s/events" % self.unit["id"], {
            "type": "medication", "date": str(today()), "product_id": product.id}, self.ada)
        banner = self.ok("/home", token=self.ada)["banner"]
        self.assertEqual(banner["kind"], "withdrawal")
        self.assertTrue(banner["text"].startswith("Pen A: don't sell eggs until "), banner["text"])

    def test_spotlight_follows_approved_rules_and_season(self):
        product = self.product()
        rule = self.env["kach_vet.recommendation.rule"].create({
            "name": "Test rule", "product_id": product.id, "rationale": "Test",
            "species_ids": [(6, 0, self.poultry.ids)]})
        self.assertFalse(self.ok("/home", token=self.ada)["spotlight"], "a draft rule shows nothing")
        rule.state = "approved"
        self.assertEqual(self.ok("/home", token=self.ada)["spotlight"]["name"], "Testflox 20")
        month = today().month
        season = self.env["kach_vet.season"].create({
            "name": "Test season", "from_month": str(month % 12 + 1), "to_month": str((month + 1) % 12 + 1)})
        rule.season_id = season
        self.assertFalse(self.ok("/home", token=self.ada)["spotlight"])
        # the rains came early: recorded dates win over the usual months
        season.period_ids = [(0, 0, {"name": "Early", "date_start": today(), "date_end": today()})]
        self.assertTrue(self.ok("/home", token=self.ada)["spotlight"])

    def article(self, name, **values):
        return self.env["kach_vet.article"].create(dict({
            "name": name, "state": "published", "body": "<p>Test only.</p>",
            "species_ids": [(6, 0, self.poultry.ids)]}, **values))

    def test_articles_for_own_animals(self):
        self.env["kach_vet.article"].search([]).write({"state": "archived"})
        flock = self.env["kach_vet.unit"].browse(self.unit["id"])
        flock.write({"start_date": today() - timedelta(days=22), "age_at_start_days": 1})  # day 23
        self.article("General")
        self.article("Week four", min_age_days=22, max_age_days=28)
        self.article("Laying", min_age_days=120)
        self.article("Early days", max_age_days=7)
        month = today().month
        now = self.env["kach_vet.season"].create({"name": "Test now", "from_month": str(month), "to_month": str(month)})
        later = self.env["kach_vet.season"].create({
            "name": "Test later", "from_month": str(month % 12 + 1), "to_month": str(month % 12 + 1)})
        self.article("Now", season_id=now.id)
        self.article("Later", season_id=later.id)
        learn = self.ok("/home", token=self.ada)["learn"]
        self.assertTrue(learn["personal"])
        self.assertEqual([(i["name"], i["reason"]) for i in learn["items"]],
                         [("Now", "For Pen A, test now"), ("Week four", "For Pen A, day 23"), ("General", None)])
        # Learn: the same choice as a shelf; everything stays findable; nobody else sees Ada's flock
        shelf = self.ok("/articles?shelves=1", token=self.ada)["shelves"][0]
        self.assertEqual((shelf["id"], [i["name"] for i in shelf["items"]]), ("mine", ["Now", "Week four"]))
        self.assertIn("Laying", [i["name"] for i in self.ok("/articles", token=self.ada)["items"]])
        self.assertNotIn("Pen A", str(self.ok("/articles?shelves=1", token=self.ben)))
        self.assertFalse(self.ok("/home", token=self.ben)["learn"]["personal"])
        # an unknown age is not guessed
        flock.start_date = False
        learn = self.ok("/home", token=self.ada)["learn"]
        self.assertEqual([i["reason"] for i in learn["items"] if i["reason"]], ["For Pen A, test now"])

    def test_flocks_take_turns_and_changes_need_approval(self):
        self.env["kach_vet.article"].search([]).write({"state": "archived"})
        self.ok("/farms/%s/units" % self.farm["id"], {"name": "Pen B", "species_id": self.poultry.id,
                "purpose": "layer", "initial_count": 10, "start_date": str(today() - timedelta(days=200))}, self.ada)
        old = self.article("Old birds", min_age_days=150)
        for number in range(5):
            self.article("Chicks %s" % number, max_age_days=10)
        names = [i["name"] for i in self.ok("/home", token=self.ada)["learn"]["items"]]
        self.assertEqual(len(names), 4)
        self.assertIn("Old birds", names)
        old.min_age_days = 500
        self.assertEqual(old.state, "review")
        self.assertIn("Old birds", [i["name"] for i in self.ok("/home", token=self.ada)["learn"]["items"]], "still the approved range")
        with self.assertRaises(ValidationError):
            self.article("Backwards", min_age_days=9, max_age_days=3)
        with self.assertRaises(ValidationError):
            self.article("No species", min_age_days=9, species_ids=False)

    def test_writer_chooses_who_an_article_is_for(self):
        self.env["kach_vet.article"].search([]).write({"state": "archived"})
        self.article("Broiler guide", purpose="broiler")
        self.article("Layer guide", purpose="layer")
        self.article("For both")
        items = self.ok("/home", token=self.ada)["learn"]["items"]
        self.assertEqual([(i["name"], i["reason"]) for i in items], [("Broiler guide", "For Pen A, broilers"), ("For both", None)])
        with self.assertRaises(ValidationError):
            self.article("Wrong", purpose="dairy")

    def test_season_template_and_periods(self):
        season = self.env["kach_vet.season"].create({"name": "Test dry", "from_month": "11", "to_month": "3"})
        self.assertEqual(season._kach_vet_window(date(2027, 1, 10)), (date(2026, 11, 1), date(2027, 3, 31)))
        self.assertTrue(season._kach_vet_in_force(date(2027, 2, 1)))
        self.assertFalse(season._kach_vet_in_force(date(2027, 6, 1)))
        season.period_ids = [(0, 0, {"name": "2026/27", "date_start": date(2026, 11, 20), "date_end": date(2027, 2, 20)})]
        self.assertFalse(season._kach_vet_in_force(date(2027, 3, 1)), "that year it ended early")
        self.assertTrue(season._kach_vet_in_force(date(2028, 3, 1)), "other years follow the months")
        with self.assertRaises(ValidationError):
            season.period_ids = [(0, 0, {"name": "Twice", "date_start": date(2027, 1, 1), "date_end": date(2027, 1, 2)})]

    def test_email_confirmation(self):
        partner = self.env["res.users"].search([("login", "=", "ada@example.com")]).partner_id
        self.assertTrue(self.env["mail.mail"].search([("subject", "=", "Confirm your email address"),
                                                      ("email_to", "=", "ada@example.com")]), "sent at sign-up")
        self.assertEqual(self.ok("/home", token=self.ada)["banner"]["kind"], "email")
        self.assertEqual(self.call("/email/verify", {"token": "not-a-token"})[0], 410)
        token = hash_sign(self.env, "kach_vet-verify-email", [partner.id, partner.email_normalized], expiration_hours=1)
        self.ok("/email/verify", {"token": token})
        self.assertTrue(partner.kach_vet_email_verified)
        self.assertIsNone(self.ok("/home", token=self.ada)["banner"])
        partner.email = "new@example.com"
        self.assertFalse(partner.kach_vet_email_verified, "a new address is not confirmed")
        self.assertEqual(self.call("/email/verify", {"token": token})[0], 410, "the old link no longer counts")
