"""Records behind sign-in and the API: one-time codes, devices, consent, rate limits, retries."""
import hashlib
import hmac
import logging
import secrets
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.http import request
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

API_SCOPE = "kach_vet"
DEVICE_DAYS = 60
OTP_MINUTES = 5
OTP_ATTEMPTS = 5


class KachVetRate(models.Model):
    _name = "kach_vet.rate"
    _description = "API rate limit counter"

    bucket = fields.Char(required=True)
    window_start = fields.Datetime(required=True)
    hits = fields.Integer(default=0)

    _sql_constraints = [("bucket_uniq", "unique(bucket)", "One counter per bucket.")]

    @api.model
    def hit(self, bucket, limit, seconds):
        """Return 0 if allowed, else the seconds to wait. Counted in its own transaction, so a
        request that later fails (a wrong password, say) still counts."""
        with self.pool.cursor() as cr:
            cr.execute("""
                INSERT INTO kach_vet_rate (bucket, window_start, hits)
                     VALUES (%(bucket)s, (now() at time zone 'utc'), 1)
                ON CONFLICT (bucket) DO UPDATE SET
                    hits = CASE WHEN kach_vet_rate.window_start < (now() at time zone 'utc') - make_interval(secs => %(secs)s)
                                THEN 1 ELSE kach_vet_rate.hits + 1 END,
                    window_start = CASE WHEN kach_vet_rate.window_start < (now() at time zone 'utc') - make_interval(secs => %(secs)s)
                                THEN (now() at time zone 'utc') ELSE kach_vet_rate.window_start END
                RETURNING hits, extract(epoch FROM window_start + make_interval(secs => %(secs)s) - (now() at time zone 'utc'))
            """, {"bucket": bucket, "secs": seconds})
            hits, remaining = cr.fetchone()
        return max(int(remaining) + 1, 1) if hits > limit else 0

    @api.autovacuum
    def _gc_rates(self):
        self.search([("window_start", "<", fields.Datetime.now() - timedelta(days=2))]).unlink()


class KachVetIdempotency(models.Model):
    _name = "kach_vet.idempotency"
    _description = "Idempotent request result"

    key = fields.Char(required=True)
    user_ref = fields.Integer(required=True)
    route = fields.Char(required=True)
    response = fields.Text(required=True)
    status = fields.Integer(default=200)

    _sql_constraints = [("key_uniq", "unique(key, user_ref, route)", "Duplicate request.")]

    @api.model
    def find(self, key, route):
        return self.sudo().search(  # sudo: the store is internal; scoped to the caller's own uid
            [("key", "=", key[:64]), ("user_ref", "=", self.env.uid), ("route", "=", route)], limit=1)

    @api.model
    def remember(self, key, route, response, status):
        self.sudo().create({"key": key[:64], "user_ref": self.env.uid, "route": route,  # sudo: internal store
                            "response": response, "status": status})

    @api.autovacuum
    def _gc_results(self):
        self.search([("create_date", "<", fields.Datetime.now() - timedelta(hours=24))]).unlink()


class KachVetOtp(models.Model):
    _name = "kach_vet.otp"
    _description = "One-time sign-in code"
    _order = "id desc"

    phone = fields.Char(required=True, index=True)
    # a 6-digit code is easy to recover from its hash, so these stay with system administrators
    salt = fields.Char(required=True, groups="base.group_system")
    code_hash = fields.Char(required=True, groups="base.group_system")
    expires_at = fields.Datetime(required=True)
    attempts = fields.Integer(default=0)
    used = fields.Boolean(default=False)

    @api.model
    def _hash(self, salt, code):
        return hashlib.sha256((salt + code).encode()).hexdigest()

    @api.model
    def issue(self, phone):
        """Create a code for `phone` and text it."""
        code = "%06d" % secrets.randbelow(1000000)
        salt = secrets.token_hex(8)
        self.search([("phone", "=", phone), ("used", "=", False)]).write({"used": True})
        self.create({"phone": phone, "salt": salt, "code_hash": self._hash(salt, code),
                     "expires_at": fields.Datetime.now() + timedelta(minutes=OTP_MINUTES)})
        self._send(phone, code)

    @api.model
    def _send(self, phone, code):
        if self.env["ir.config_parameter"].sudo().get_param("kach_vet.otp_debug"):
            _logger.warning("KachCare OTP for %s is %s (kach_vet.otp_debug is on; turn it off in production)",
                            phone, code)
            return
        sms = self.env["sms.sms"].sudo().create({  # sudo: customers cannot create SMS records
            "number": phone, "body": _("%s is your KachCare code. It expires in 5 minutes.") % code})
        sms.send(unlink_sent=False)
        if sms.exists() and sms.state == "error":
            raise UserError(_("We couldn't send a text. Try again, or sign in with your email."))

    @api.model
    def verify(self, phone, code, consume=True):
        """Return (ok, message). The attempt is committed by the caller even when wrong."""
        otp = self.search([("phone", "=", phone), ("used", "=", False)], limit=1)
        if not otp:
            return False, _("Request a new code.")
        if otp.expires_at < fields.Datetime.now():
            return False, _("This code has expired. Request a new one.")
        if otp.attempts >= OTP_ATTEMPTS:
            return False, _("Too many tries. Request a new code.")
        if not hmac.compare_digest(otp.code_hash, self._hash(otp.salt, str(code or ""))):
            otp.attempts += 1
            left = OTP_ATTEMPTS - otp.attempts
            return False, (_("That code isn't right. %s tries left.") % left) if left else _(
                "Too many tries. Request a new code.")
        if consume:
            otp.used = True
        return True, ""

    @api.autovacuum
    def _gc_codes(self):
        self.search([("create_date", "<", fields.Datetime.now() - timedelta(days=90))]).unlink()


class KachVetDevice(models.Model):
    _name = "kach_vet.device"
    _description = "Signed-in device"
    _order = "last_seen desc"

    user_id = fields.Many2one("res.users", required=True, index=True, ondelete="cascade")
    name = fields.Char(default="Phone")
    platform = fields.Selection([("android", "Android"), ("ios", "iOS"), ("web", "Web")], default="android")
    push_token = fields.Char()
    app_version = fields.Char()
    key_index = fields.Char(index=True, groups="base.group_system")
    apikey_id = fields.Integer(groups="base.group_system")
    expires_at = fields.Datetime()
    last_seen = fields.Datetime()
    revoked = fields.Boolean(default=False)
    session_ref = fields.Char(index=True, copy=False, groups="base.group_system", help="Set for browser sign-ins.")

    @api.model
    def issue_token(self, user, info):
        """Create a device and its Odoo API key for `user`. Only the auth service calls this."""
        keys = self.env["res.users.apikeys"].with_user(user)
        token = keys._generate(API_SCOPE, str(info.get("name") or "KachCare app")[:60])
        self.env.cr.execute("SELECT max(id) FROM res_users_apikeys WHERE user_id = %s AND scope = %s",
                            (user.id, API_SCOPE))
        self.sudo().create({  # sudo: devices are written only here and by revoke()
            "user_id": user.id, "name": str(info.get("name") or "Phone")[:60],
            "platform": info.get("platform") if info.get("platform") in ("android", "ios", "web") else "android",
            "push_token": str(info.get("push_token") or "")[:200] or False,
            "app_version": str(info.get("app_version") or "")[:30] or False,
            "key_index": token[:8], "apikey_id": self.env.cr.fetchone()[0],
            "expires_at": fields.Datetime.now() + timedelta(days=DEVICE_DAYS), "last_seen": fields.Datetime.now(),
        })
        return token

    @api.model
    def authenticate(self, token):
        """uid for a live bearer token, else None."""
        uid = self.env["res.users.apikeys"].sudo()._check_credentials(scope=API_SCOPE, key=token)
        if not uid:
            return None
        device = self.sudo().search([("user_id", "=", uid), ("key_index", "=", token[:8]), ("revoked", "=", False),
                                     ("expires_at", ">", fields.Datetime.now())], limit=1)
        if not device:
            return None
        # Not on every request: the app sends several at once, and they would wait for each other's write.
        if not device.last_seen or device.last_seen < fields.Datetime.now() - timedelta(minutes=10):
            device.write({"last_seen": fields.Datetime.now(),
                          "expires_at": fields.Datetime.now() + timedelta(days=DEVICE_DAYS)})
        return uid

    @api.model
    def _kach_vet_web_register(self, user, name):
        """Remember a browser sign-in so it can be listed and ended. Returns the session's reference."""
        ref = secrets.token_urlsafe(24)
        self.sudo().create({"user_id": user.id, "name": name[:60], "platform": "web", "session_ref": ref,  # sudo: internal
                            "expires_at": fields.Datetime.now() + timedelta(days=DEVICE_DAYS),
                            "last_seen": fields.Datetime.now()})
        return ref

    @api.model
    def _kach_vet_web_seen(self, ref):
        """True while this browser sign-in has not been ended."""
        device = self.sudo().search([("session_ref", "=", ref), ("revoked", "=", False)], limit=1)
        if device and (not device.last_seen or device.last_seen < fields.Datetime.now() - timedelta(minutes=10)):
            device.write({"last_seen": fields.Datetime.now(),
                          "expires_at": fields.Datetime.now() + timedelta(days=DEVICE_DAYS)})
        return bool(device)

    def revoke(self):
        for device in self.sudo():  # sudo: the API key row is not writable by customers
            key = self.env["res.users.apikeys"].sudo().browse(device.apikey_id).exists()
            if key:
                key._remove()
            device.write({"revoked": True, "push_token": False})


AUDIT_KEEP_YEARS = 3


class KachVetAudit(models.Model):
    """Sensitive actions: who, what, when and from where."""
    _name = "kach_vet.audit"
    _description = "Audit log"
    _order = "id desc"

    user_id = fields.Many2one("res.users", required=True, index=True)
    action = fields.Char(required=True, index=True)
    res_model = fields.Char()
    res_id = fields.Integer()
    ip = fields.Char()
    user_agent = fields.Char()
    changes = fields.Json()
    changes_text = fields.Char("Details", compute="_compute_changes_text")

    @api.depends("changes")
    def _compute_changes_text(self):
        for row in self:
            row.changes_text = ", ".join("%s: %s" % item for item in (row.changes or {}).items())

    @api.model
    def _kach_vet_log(self, action, record, changes=None):
        http = request and request.httprequest
        self.sudo().create({"user_id": self.env.uid, "action": action, "res_model": record._name, "res_id": record.id, "changes": changes or False,
                            "ip": http.remote_addr if http else False,
                            "user_agent": http.user_agent.string[:200] if http else False})

    def write(self, vals):
        raise UserError(_("The audit log cannot be changed."))

    def unlink(self):
        # only the retention job (superuser) removes rows
        if not (self.env.su and self.env.context.get("kach_vet_retention")):
            raise UserError(_("The audit log cannot be changed."))
        return super().unlink()

    @api.autovacuum
    def _gc_audit(self):
        limit = fields.Datetime.now() - relativedelta(years=AUDIT_KEEP_YEARS)
        self.sudo().with_context(kach_vet_retention=True).search([("create_date", "<", limit)]).unlink()


class KachVetConsent(models.Model):
    """Append-only: a withdrawal is a new row."""
    _name = "kach_vet.consent"
    _description = "Consent record"
    _order = "id desc"

    partner_id = fields.Many2one("res.partner", required=True, index=True, ondelete="cascade")
    consent_type = fields.Selection(
        [("terms", "Terms of use"), ("privacy", "Privacy policy"), ("marketing", "Marketing"),
         ("analytics", "Analytics"), ("vet_sharing", "Data sharing with vets")], required=True)
    granted = fields.Boolean(required=True)
    policy_version = fields.Char(required=True, default="1.0")
    ip = fields.Char()
    channel = fields.Char()

    @api.model_create_multi
    def create(self, vals_list):
        rows = super().create(vals_list)
        for row in rows.filtered(lambda r: r.consent_type == "marketing"):
            row.partner_id.sudo().kach_vet_contact_ok = row.granted  # sudo: mirrors the consent just recorded
        return rows

    def write(self, vals):
        raise UserError(_("Consent records cannot be changed."))
