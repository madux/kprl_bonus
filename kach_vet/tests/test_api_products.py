from odoo.exceptions import UserError
from odoo.tests import tagged

from .test_api_farms import FarmCase


@tagged("post_install", "-at_install", "kach_vet")
class TestProductsApi(FarmCase):

    def setUp(self):
        super().setUp()
        self.product = self.env["product.template"].create({
            "name": "Testflox 20", "kach_vet_is_vet_product": True, "kach_vet_category": "antibiotic",
            "kach_vet_indications": "Test respiratory use", "kach_vet_dosage": "Test dose", "kach_vet_state": "approved",
            "kach_vet_species_ids": [(6, 0, self.poultry.ids)], "kach_vet_withdrawal_meat_days": 7,
            "kach_vet_dose_ids": [(0, 0, {"species_id": self.poultry.id, "dose": "1 ml per litre"})]})

    def get(self, path, token=None):
        return self.call(path, token=token)

    def names(self, query):
        return [i["name"] for i in self.ok("/products" + query)["items"]]

    def test_search_is_typo_tolerant_and_logged(self):
        self.names("?q=nothingyet")
        self.assertFalse(self.env["kach_vet.event"].search([("query", "=", "nothingyet")]), "not without consent")
        self.ok("/me/consents", {"type": "analytics", "granted": True})
        self.assertIn("Testflox 20", self.names("?q=testflox"))
        self.assertIn("Testflox 20", self.names("?q=testflx"))
        self.assertEqual(self.names("?q=zzzzqqqq"), [])
        self.assertTrue(self.env["kach_vet.event"].search([("query", "=", "zzzzqqqq"), ("result_count", "=", 0)]))
        self.env["kach_vet.synonym"].create({"term": "chest trouble", "means": "respiratory"})
        self.assertIn("Testflox 20", self.names("?q=chest+trouble"))

    def test_customers_see_the_approved_version_until_a_new_one_is_approved(self):
        self.product.write({"kach_vet_dosage": "Unapproved dose", "name": "Renamed"})
        self.assertEqual(self.product.kach_vet_state, "review")
        data = self.ok("/products/%s" % self.product.id)
        self.assertEqual((data["name"], data["dosage"], data["version"]), ("Testflox 20", "Test dose", 1))
        self.assertIn("Unapproved dose", self.product.kach_vet_diff)

    def test_four_eyes(self):
        def user(login):
            return self.env["res.users"].create({"name": login, "login": login, "groups_id": [(6, 0, [
                self.env.ref("base.group_user").id, self.env.ref("kach_vet.group_kach_vet_approver").id])]})
        first, second = user("kach_first"), user("kach_second")
        product = self.product.with_user(first)
        product.write({"kach_vet_dosage": "New dose"})
        with self.assertRaises(UserError):
            product.action_kach_vet_approve()
        self.product.with_user(second).action_kach_vet_approve()
        self.assertEqual(self.product.kach_vet_version, 2)

    def test_withdrawn_product(self):
        self.product.action_kach_vet_retire()
        self.assertNotIn("Testflox 20", self.names("?q=testflox"))
        self.assertEqual(self.ok("/products/%s" % self.product.id), {"id": self.product.id, "name": "Testflox 20", "withdrawn": True})
        self.product.kach_vet_withdrawn_on = "2000-01-01"
        self.assertEqual(self.get("/products/%s" % self.product.id)[0], 404)

    def test_saved_and_where_to_buy(self):
        self.ok("/me/saved", {"product_id": self.product.id}, self.ada)
        self.assertEqual(len(self.ok("/products?saved=1", token=self.ada)["items"]), 1)
        self.assertEqual(self.ok("/products?saved=1", token=self.ben)["items"], [])
        self.env["res.partner"].search([("kach_vet_listed", "=", True)]).kach_vet_listed = False
        self.env["res.partner"].create([{"name": "Listed", "kach_vet_listed": True}, {"name": "Private", "phone": "080"}])
        self.assertEqual([d["name"] for d in self.ok("/distributors")["items"]], ["Listed"])

    def test_link_preview_shows_published_content_only(self):
        url = "/app/products/%s-testflox-20" % self.product.id
        self.assertIn('og:title" content="Testflox 20', self.url_open(url).text)
        self.product.action_kach_vet_retire()
        self.assertNotIn("og:title", self.url_open(url).text)
