"""Sign-up, sign-in and the current user.

This is the authentication service: the only controller that uses sudo() on users, because the
caller has no account yet or is proving who they are.
"""
from odoo import _, fields, http
from odoo.exceptions import AccessDenied
from odoo.http import request

from .base import ApiError, api_route, check_rate, client_ip, invalid
from .validators import Form, ng_phone

MIN_PASSWORD = 8


def session_payload(user=None):
    """What the clients know about the signed-in user (also embedded in the web shell)."""
    user = user or request.env.user
    if user._is_public():
        return {"user": None, "csrf": request.csrf_token()}
    partner = user.partner_id
    employee = user.employee_id if user._is_internal() else False
    return {
        "csrf": request.csrf_token(),
        "user": {
            "id": user.id, "name": partner.name, "first_name": (partner.name or "").split(" ")[0],
            "email": partner.email or None,
            "email_verified": not user.share or partner.sudo().kach_vet_email_verified, "phone": partner.kach_vet_phone or partner.phone or None,
            "account_type": partner.kach_vet_type or "customer",
            "keeps_pets": partner.kach_vet_keeps_pets, "has_farm": partner.kach_vet_has_farm,
            "onboarding_step": partner.kach_vet_onboarding_step,
            "species_ids": partner.kach_vet_species_ids.ids,
            "needs_profile": user.share and partner.kach_vet_onboarding_step < 4,
            "needs_consent": user.share and partner.sudo()._kach_vet_needs_consent(),
            "is_vet": bool(employee and employee.kach_vet_is_vet),
            "is_staff": not user.share,
            "pro": user.has_group("kach_vet.group_kach_vet_vet"),
            "distributor": bool(partner._kach_vet_distributor()),
            # sudo: yes or no only
            "assistant": request.env["kach_vet.ai.chat"].sudo()._kach_vet_open_to(user),
        },
    }


def _find_by_phone(phone):
    """The portal (customer) account for a phone number. Staff accounts never sign in by SMS."""
    return request.env["res.users"].sudo().search(
        [("partner_id.kach_vet_phone", "=", phone), ("share", "=", True), ("active", "=", True)], limit=1)


def _start_session(user):
    """Sign a portal user in after a verified SMS code (no password)."""
    session = request.session
    session.pre_login, session.pre_uid = user.login, user.id
    session.uid = None
    session.finalize(request.env)
    request.update_env(user=user.id)


def _device_name():
    agent = request.httprequest.user_agent.string
    browser = next((name for mark, name in (("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"),
                                            ("Chrome/", "Chrome"), ("Safari/", "Safari")) if mark in agent), "Browser")
    system = next((name for mark, name in (("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"),
                                           ("Windows", "Windows"), ("Mac OS", "Mac"), ("Linux", "Linux")) if mark in agent), "")
    return "%s on %s" % (browser, system) if system else browser


def _failed_sign_in(details, user):
    # sudo: nobody is signed in yet; kept for the failed sign-in report
    request.env["kach_vet.audit"].sudo()._kach_vet_log("login_failed", user, details)


def _welcome_back(user, name):
    """After any sign-in: keep a scheduled-for-deletion account, log it, and warn about a new device."""
    partner = user.partner_id.sudo()  # sudo: the person who just proved who they are
    # a password sign-in has already cancelled it (res.users._update_last_login); a text-code one has not
    cancelled = request.env["kach_vet.data.request"].sudo()._kach_vet_cancel_deletion(partner) \
        or getattr(request, "kach_vet_deletion_cancelled", False)
    request.env["kach_vet.audit"].with_user(user).sudo()._kach_vet_log("login", user)
    others = request.env["kach_vet.device"].sudo().search_count(
        [("user_id", "=", user.id), ("revoked", "=", False), ("expires_at", ">", fields.Datetime.now())])
    if others and user.share:
        text = _("New sign-in on %s") % name
        partner._kach_vet_notify(text, _("If this wasn't you, sign it out under Account, Devices."), None, "system")
        partner._kach_vet_sms(text)
    return cancelled


def _signed_in(body, user):
    """Mobile clients send `device` and get a token; the web app keeps the session cookie."""
    device = body.get("device")
    if isinstance(device, dict):
        cancelled = _welcome_back(user, str(device.get("name") or "a phone")[:60])
        token = request.env["kach_vet.device"].sudo().issue_token(user, device)
        request.session.logout(keep_db=True)
        payload = session_payload(user)
        payload["access_token"] = token
        return dict(payload, deletion_cancelled=cancelled)
    name = _device_name()
    cancelled = _welcome_back(request.env.user, name)
    request.session["kach_vet_device"] = request.env["kach_vet.device"].sudo()._kach_vet_web_register(
        request.env.user, name)
    return dict(session_payload(request.env.user), deletion_cancelled=cancelled)


class AuthController(http.Controller):

    @api_route("/me", auth="optional")
    def me(self, body):
        return session_payload()

    @api_route("/email/verify", methods=("POST",), auth="public", rate=(20, 900))
    def verify_email(self, body):
        partner = request.env["res.partner"]._kach_vet_confirm_email(str(body.get("token") or ""))
        if not partner:
            raise ApiError(410, "expired", "This link has expired or the address has changed. Ask for a new one.")
        return {"email": partner.email}

    @api_route("/me/email/verification", methods=("POST",), rate=(3, 3600))
    def send_verification(self, body):
        partner = request.env.user.partner_id.sudo()  # sudo: the caller's own contact
        if not partner.email_normalized:
            raise ApiError(422, "business_rule", "Add an email address first.")
        if not partner.kach_vet_email_verified:
            partner._kach_vet_send_verification()
        return {"ok": True, "verified": partner.kach_vet_email_verified}

    @api_route("/auth/signup", methods=("POST",), auth="public", rate=(5, 3600))
    def signup(self, body):
        form = Form(body)
        first = form.person_name("first_name", "first name")
        last = form.person_name("last_name", "last name")
        email = form.email()
        phone = form.phone()
        password = body.get("password") if isinstance(body.get("password"), str) else ""
        if len(password) < MIN_PASSWORD:
            form.errors["password"] = "Use at least %s characters." % MIN_PASSWORD
        if body.get("accept_terms") is not True:
            form.errors["accept_terms"] = "You must accept the Terms of Use and Privacy Policy."
        if form.errors:
            raise invalid(form.errors)

        Users = request.env["res.users"].sudo().with_context(no_reset_password=True, active_test=False)
        if Users.search_count([("login", "=", email)]):
            raise ApiError(409, "duplicate", "An account with this email already exists. Sign in instead.",
                           {"email": "Already registered."})
        if _find_by_phone(phone):
            raise ApiError(409, "duplicate", "An account with this phone number already exists.",
                           {"phone": "Already registered."})
        user = Users.create({
            "name": "%s %s" % (first, last), "login": email, "email": email, "password": password,
            "groups_id": [(6, 0, [request.env.ref("base.group_portal").id])],
        })
        partner = user.partner_id
        partner.write({"phone": phone, "kach_vet_phone": phone, "kach_vet_type": "customer",
                       "kach_vet_source": "app", "kach_vet_consent": True,
                       "country_id": request.env.ref("base.ng").id})
        consents = [("terms", True), ("privacy", True), ("marketing", body.get("accept_marketing") is True)]
        request.env["kach_vet.consent"].sudo().create([
            {"partner_id": partner.id, "consent_type": kind, "granted": granted, "ip": client_ip(),
             "channel": "app" if body.get("device") else "web"} for kind, granted in consents])

        partner._kach_vet_send_verification()
        if not body.get("device"):
            _start_session(user)
        return _signed_in(body, user), 201

    @api_route("/auth/login", methods=("POST",), auth="public", rate=(10, 300), atomic=False)
    def login(self, body):
        form = Form(body)
        login = form.email()
        password = body.get("password") if isinstance(body.get("password"), str) else ""
        if not password:
            form.errors["password"] = "Enter your password."
        if form.errors:
            raise invalid(form.errors)
        check_rate("login:%s" % login, 8, 900)
        try:
            uid = request.session.authenticate(request.db, login, password)
        except AccessDenied:
            _failed_sign_in({"method": "password", "login": login},
                            request.env["res.users"].sudo().search([("login", "=", login)], limit=1))
            raise
        if not uid and not request.session.uid:
            # two-factor accounts stop half-way; staff use the Odoo sign-in page
            request.session.logout(keep_db=True)
            raise ApiError(403, "forbidden", "This account uses two-step sign-in. Use the Odoo sign-in page.")
        request.update_env(user=request.session.uid)
        return _signed_in(body, request.env.user)

    @api_route("/auth/otp/request", methods=("POST",), auth="public", rate=(10, 3600))
    def otp_request(self, body):
        phone = ng_phone(body.get("phone"))
        if not phone:
            raise invalid({"phone": "Enter a valid Nigerian mobile number, like 0803 123 4567."})
        check_rate("otp-gap:%s" % phone, 1, 60)
        check_rate("otp-phone:%s" % phone, 5, 3600)
        # Same answer whether or not the number is registered.
        if _find_by_phone(phone):
            request.env["kach_vet.otp"].sudo().issue(phone)
        return {"phone": phone, "expires_in": 300, "resend_in": 60}

    @api_route("/auth/otp/verify", methods=("POST",), auth="public", rate=(20, 900))
    def otp_verify(self, body):
        phone = ng_phone(body.get("phone"))
        if not phone:
            raise invalid({"phone": "Enter a valid Nigerian mobile number."})
        ok, message = request.env["kach_vet.otp"].sudo().verify(phone, body.get("code"))
        user = _find_by_phone(phone) if ok else False
        if not ok or not user:
            # returned, not raised, so the attempt counter is not rolled back
            _failed_sign_in({"method": "text code", "phone": phone}, _find_by_phone(phone))
            return {"ok": False, "message": message or _("That code isn't right.")}, 200
        if not body.get("device"):
            _start_session(user)
        return dict(_signed_in(body, user), ok=True)

    @api_route("/auth/logout", methods=("POST",), auth="optional")
    def logout(self, body):
        header = request.httprequest.headers.get("Authorization", "")
        if header.startswith("Bearer "):
            request.env["kach_vet.device"].sudo().search(
                [("user_id", "=", request.env.uid), ("key_index", "=", header[7:15])]).revoke()
        else:
            ref = request.session.get("kach_vet_device")
            if ref:
                request.env["kach_vet.device"].sudo().search([("session_ref", "=", ref)]).revoke()
            request.session.logout(keep_db=True)
        return {"ok": True}
