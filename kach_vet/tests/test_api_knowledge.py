from odoo.exceptions import UserError
from odoo.tests import tagged

from .test_api_farms import FarmCase


@tagged("post_install", "-at_install", "kach_vet")
class TestKnowledgeApi(FarmCase):

    def setUp(self):
        super().setUp()
        self.topic = self.env.ref("kach_vet.topic_0")
        self.article = self.env["kach_vet.article"].create({
            "name": "Testosis in birds", "article_type": "disease", "summary": "Test only.", "state": "published",
            "body": "<p>Coughing test text.</p>", "species_ids": [(6, 0, self.poultry.ids)], "topic_ids": [(6, 0, self.topic.ids)]})

    def names(self, query):
        return [i["name"] for i in self.ok("/articles" + query)["items"]]

    def user(self, login):
        return self.env["res.users"].create({"name": login, "login": login, "groups_id": [(6, 0, [
            self.env.ref("base.group_user").id, self.env.ref("kach_vet.group_kach_vet_approver").id])]})

    def test_list_search_and_shelves(self):
        self.assertIn("Testosis in birds", self.names("?q=testosis"))
        self.assertIn("Testosis in birds", self.names("?q=coughing&species=%s" % self.poultry.id))
        self.assertIn("Testosis in birds", self.names("?topic=%s&type=disease" % self.topic.id))
        self.assertEqual(self.names("?type=video&q=testosis"), [])
        shelves = {s["id"] for s in self.ok("/articles?shelves=1")["shelves"]}
        self.assertTrue({"disease", "new"} <= shelves)

    def test_reader_keeps_the_approved_version(self):
        self.article.write({"body": "<p>Unapproved text.</p>", "name": "Renamed"})
        self.assertEqual(self.article.state, "review")
        data = self.ok("/articles/%s" % self.article.id)
        self.assertEqual((data["name"], data["version"]), ("Testosis in birds", 1))
        self.assertIn("Coughing test text", data["body"])
        self.assertIn("Unapproved text", self.article.diff)
        self.article.action_unpublish()
        self.assertEqual(self.get_status("/articles/%s" % self.article.id), 404)

    def get_status(self, path):
        return self.call(path)[0]

    def test_four_eyes_and_unpublished_products(self):
        first, second = self.user("kach_art_first"), self.user("kach_art_second")
        self.article.with_user(first).write({"summary": "Changed."})
        with self.assertRaises(UserError):
            self.article.with_user(first).action_publish()
        product = self.env["product.template"].create({"name": "Not yet approved", "kach_vet_is_vet_product": True})
        self.article.product_ids = product
        with self.assertRaises(UserError):
            self.article.with_user(second).action_publish()
        self.article.product_ids = False
        self.article.with_user(second).action_publish()
        self.assertEqual(self.article.version, 2)

    def test_published_copy_of_editor_pictures_is_public(self):
        picture = self.env["ir.attachment"].create({"name": "p.png", "raw": b"x", "res_model": "kach_vet.article",
                                                    "res_id": self.article.id})
        other = self.env["ir.attachment"].create({"name": "private.png", "raw": b"y"})
        self.article.body = '<p><img src="/web/image/%s"/><img src="/web/image/%s"/></p>' % (picture.id, other.id)
        body = str(self.article._kach_vet_public_body())
        self.assertNotIn('/web/image/%s"' % picture.id, body)
        self.assertIn('/web/image/%s"' % other.id, body)
        self.assertFalse(other.public)

    def test_feedback_saved_and_link_preview(self):
        path = "/articles/%s/feedback" % self.article.id
        self.ok(path, {"helpful": False, "reason": "missing"}, self.ada)
        self.ok(path, {"helpful": True}, self.ada)
        self.assertEqual((self.article.helpful_yes, self.article.helpful_no), (1, 0))
        self.ok("/me/saved", {"article_id": self.article.id}, self.ada)
        self.assertEqual(len(self.ok("/articles?saved=1", token=self.ada)["items"]), 1)
        self.assertEqual(self.ok("/articles?saved=1", token=self.ben)["items"], [])
        page = self.url_open("/app/learn/a/%s-testosis" % self.article.id).text
        self.assertIn('og:title" content="Testosis in birds', page)
        self.assertIn("KachCare", self.url_open("/app/offline-shell").text)
