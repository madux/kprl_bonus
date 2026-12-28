import json

from odoo.tests import HttpCase, TransactionCase, tagged

from ..controllers.validators import ng_phone


@tagged("post_install", "-at_install", "kach_vet")
class TestPhone(TransactionCase):

    def test_same_number_written_three_ways(self):
        for raw in ("08031234567", "8031234567", "+2348031234567", "234 803 123 4567"):
            self.assertEqual(ng_phone(raw), "+2348031234567", raw)

    def test_rejects_non_mobile(self):
        for raw in ("", "0123456789", "+14155550100", "080312345"):
            self.assertIsNone(ng_phone(raw), raw)


@tagged("post_install", "-at_install", "kach_vet")
class TestAuthApi(HttpCase):

    def setUp(self):
        super().setUp()
        self.env["kach_vet.rate"].sudo().search([]).unlink()  # counters left by earlier use of this database
        self.env["ir.config_parameter"].sudo().set_param("kach_vet.otp_debug", "1")

    def call(self, path, body=None, headers=None):
        head = {"X-KachVet-Client": "test", **(headers or {})}
        if body is not None:
            head["Content-Type"] = "application/json"
        response = self.url_open("/api/v1" + path, data=None if body is None else json.dumps(body), headers=head)
        return response.status_code, response.json()

    def signup(self, **over):
        body = {"first_name": "Ada", "last_name": "Obi", "email": "ada@example.com", "phone": "08031234567",
                "password": "a-long-password", "accept_terms": True, "device": {"platform": "android"}}
        body.update(over)
        return self.call("/auth/signup", body)

    def test_signup_creates_portal_customer_with_consent(self):
        status, payload = self.signup()
        self.assertEqual(status, 201, payload)
        user = self.env["res.users"].browse(payload["data"]["user"]["id"])
        self.assertTrue(user.share)
        self.assertEqual(user.partner_id.kach_vet_phone, "+2348031234567")
        consents = self.env["kach_vet.consent"].search([("partner_id", "=", user.partner_id.id)])
        self.assertEqual(set(consents.filtered("granted").mapped("consent_type")), {"terms", "privacy"})

        token = payload["data"]["access_token"]
        status, me = self.call("/me", headers={"Authorization": "Bearer " + token})
        self.assertEqual(me["data"]["user"]["id"], user.id)

        self.call("/auth/logout", {}, headers={"Authorization": "Bearer " + token})
        status, again = self.call("/me", headers={"Authorization": "Bearer " + token})
        self.assertEqual(status, 401, again)

    def test_signup_validation_and_duplicates(self):
        status, payload = self.signup(accept_terms=False, password="short")
        self.assertEqual(status, 400)
        self.assertEqual(set(payload["error"]["fields"]), {"accept_terms", "password"})
        self.assertEqual(self.signup()[0], 201)
        self.assertEqual(self.signup()[0], 409)
        self.assertEqual(self.signup(email="other@example.com")[0], 409, "phone already used")

    def test_write_without_csrf_or_client_header_is_refused(self):
        response = self.url_open("/api/v1/auth/logout", data="{}", headers={"Content-Type": "application/json"})
        self.assertEqual(response.status_code, 403)

    def test_login_with_password(self):
        self.signup()
        status, payload = self.call("/auth/login", {"email": "ada@example.com", "password": "a-long-password"})
        self.assertEqual(status, 200, payload)

    def test_login_wrong_password(self):
        self.signup()
        status, payload = self.call("/auth/login", {"email": "ada@example.com", "password": "nope"})
        self.assertEqual(status, 401, payload)

    def test_otp_attempts_are_counted_and_capped(self):
        self.signup()
        status, payload = self.call("/auth/otp/request", {"phone": "08031234567"})
        self.assertEqual(status, 200, payload)
        for _ in range(5):
            status, payload = self.call("/auth/otp/verify", {"phone": "08031234567", "code": "abc"})
            self.assertFalse(payload["data"]["ok"])
        self.assertIn("Too many", payload["data"]["message"])
        status, payload = self.call("/auth/otp/request", {"phone": "08031234567"})
        self.assertEqual(status, 429, "a second code within 60 seconds")

    def test_staff_cannot_sign_in_by_sms(self):
        admin = self.env.ref("base.user_admin")
        admin.partner_id.kach_vet_phone = "+2348099999999"
        status, payload = self.call("/auth/otp/request", {"phone": "08099999999"})
        self.assertEqual(status, 200, "same answer as for any number")
        self.assertFalse(self.env["kach_vet.otp"].search([("phone", "=", "+2348099999999")]))
