"""Account, preferences, privacy and signed-in devices (plan S25). Every route acts only on the caller."""
import base64
import logging
from datetime import timedelta

from odoo import _, fields, http
from odoo.exceptions import AccessDenied
from odoo.http import request

from .animals import MAX_PHOTO, RESTORE_DAYS
from .auth import MIN_PASSWORD, _find_by_phone
from .base import ApiError, api_route, check_rate, client_ip, invalid, not_found, signed_in_file
from .validators import Form

_logger = logging.getLogger(__name__)

TOPICS = ("reminder", "case", "content", "product")
CHANNELS = ("push", "sms", "email")
EXTRAS = ("missing_record", "season_advice")


def _partner():
    return request.env.user.partner_id.sudo()  # sudo: the caller's own contact only


def _customer():
    if not request.env.user.share:
        raise ApiError(403, "forbidden", "Staff accounts are managed in the KPRL back office.")
    return _partner()


def _current_device():
    """The row for the browser or phone making this call, or an empty set."""
    Device = request.env["kach_vet.device"].sudo()  # sudo: limited to the caller's own rows below
    mine = [("user_id", "=", request.env.uid)]
    header = request.httprequest.headers.get("Authorization", "")
    if header.startswith("Bearer "):
        return Device.search(mine + [("key_index", "=", header[7:15])], limit=1)
    ref = request.session.get("kach_vet_device")
    return Device.search(mine + [("session_ref", "=", ref)], limit=1) if ref else Device


def ser_profile(partner):
    employee = request.env.user.employee_id if request.env.user._is_internal() else False
    name = (partner.name or "").split(" ", 1)
    has_photo = bool(partner.with_context(bin_size=True).image_1920)
    return {
        "first_name": name[0], "last_name": name[1] if len(name) > 1 else "", "email": partner.email or None,
        "email_verified": partner.kach_vet_email_verified, "phone": partner.kach_vet_phone or partner.phone or None,
        "state_id": partner.state_id.id or None, "state": partner.state_id.name or None, "lga": partner.kach_vet_lga or None,
        "keeps_pets": partner.kach_vet_keeps_pets, "has_farm": partner.kach_vet_has_farm,
        "account_type": partner.kach_vet_type or "customer",
        # an uploaded photo changes write_date, so the browser fetches it again
        "photo_url": "/app/avatar?v=%d" % partner.write_date.timestamp() if has_photo else None,
        "professional": {"licence": employee.sudo().kach_vet_licence or None,
                         "verified": employee.sudo().kach_vet_vcn_verified}
        if employee and employee.kach_vet_is_vet else None,
    }


def ser_preferences(partner):
    prefs = partner._kach_vet_preference()
    month = fields.Date.context_today(request.env.user).strftime("%Y-%m")
    return {
        "notifications": {t: {c: prefs["%s_%s" % (t, c)] for c in CHANNELS} for t in TOPICS},
        "extras": {key: prefs[key] for key in EXTRAS},
        "quiet": {"on": prefs.quiet_on, "start": _clock(prefs.quiet_start), "end": _clock(prefs.quiet_end),
                  "case_bypass": prefs.case_bypass},
        "sms": {"used": partner.kach_vet_sms_used if partner.kach_vet_sms_month == month else 0,
                "quota": int(request.env["ir.config_parameter"].sudo().get_param("kach_vet.sms_monthly_quota", 10))},
        "consents": {kind: partner._kach_vet_consented(kind) for kind in ("marketing", "analytics")},
    }


def _clock(value):
    minutes = int(round(value * 60))
    return "%02d:%02d" % (minutes // 60, minutes % 60)


def _hours(text):
    try:
        hour, minute = (int(part) for part in str(text).split(":"))
    except ValueError:
        return None
    return hour + minute / 60 if 0 <= hour < 24 and 0 <= minute < 60 else None


def ser_export(record):
    if not record:
        return None
    return {"id": record.id, "state": record.state, "requested": record.create_date, "done": record.done_on,
            "note": record.note or None,
            "files": [{"name": a.name, "size": a.file_size, "url": "/app/export/%s" % a.id}
                      for a in record.attachment_ids]}


class AccountController(http.Controller):

    # ------------------------------------------------------------------ profile
    @api_route("/me/profile", methods=("GET", "PATCH"))
    def profile(self, body):
        partner = _partner()
        if request.httprequest.method == "GET":
            return ser_profile(partner)
        form, vals = Form(body), {}
        if "first_name" in body or "last_name" in body:
            first = form.person_name("first_name", "first name")
            last = form.person_name("last_name", "last name")
            vals["name"] = "%s %s" % (first, last)
        if "state_id" in body:
            state = request.env["res.country.state"].sudo().search(  # sudo: public list
                [("id", "=", body["state_id"] if isinstance(body["state_id"], int) else 0),
                 ("country_id.code", "=", "NG")])
            if body["state_id"] and not state:
                form.errors["state_id"] = "Choose a state."
            vals["state_id"] = state.id
        if "lga" in body:
            vals["kach_vet_lga"] = form.text("lga", maximum=80, label="LGA") or False
        for key in ("keeps_pets", "has_farm"):
            if key in body:
                vals["kach_vet_%s" % key] = body[key] is True
        email = None
        if "email" in body:
            email = form.email()
            if email == (partner.email or "").lower():
                email = None
        if email:
            self._check_email(body, form, email)
        if form.errors:
            raise invalid(form.errors)
        pets = vals.get("kach_vet_keeps_pets", partner.kach_vet_keeps_pets)
        farm = vals.get("kach_vet_has_farm", partner.kach_vet_has_farm)
        # professional and distributor types are set by KPRL, never by the person
        if partner.kach_vet_type not in ("vet", "distributor") and ("keeps_pets" in body or "has_farm" in body):
            vals["kach_vet_type"] = "farmer" if farm else "pet_owner" if pets else "customer"
        if email:
            vals["email"] = email
            request.env.user.sudo().write({"login": email})  # sudo: the caller's own sign-in, password checked
            request.session.session_token = request.env.user.sudo()._compute_session_token(request.session.sid)
        partner.write(vals)
        if email:
            partner._kach_vet_send_verification()
        return ser_profile(partner)

    def _check_email(self, body, form, email):
        """The email is also the sign-in name, so changing it needs the password."""
        if not request.env.user.share:
            form.errors["email"] = "Staff email addresses are changed in the back office."
            return
        password = body.get("password") if isinstance(body.get("password"), str) else ""
        check_rate("email-change:%s" % request.env.uid, 5, 900)
        try:
            request.env.user._check_credentials(password, {"interactive": False})
        except AccessDenied:
            form.errors["password"] = "Enter your current password."
            return
        if request.env["res.users"].sudo().with_context(active_test=False).search_count([("login", "=", email)]):
            form.errors["email"] = "Already registered."

    @api_route("/me/avatar", methods=("POST",), rate=(20, 3600))
    def avatar(self, body):
        data = body.get("image")
        if data:
            try:
                raw = base64.b64decode(str(data), validate=True)
            except ValueError:
                raise invalid({"image": "That photo could not be read."})
            if len(raw) > MAX_PHOTO:
                raise ApiError(413, "file_too_large", "That photo is too large.")
            if not (raw.startswith(b"\xff\xd8\xff") or raw.startswith(b"\x89PNG\r\n")):
                raise invalid({"image": "Use a JPEG or PNG photo."})
        partner = _partner()
        partner.write({"image_1920": data or False})
        return ser_profile(partner)

    @http.route("/app/avatar", type="http", auth="public", methods=["GET"])
    @signed_in_file
    def avatar_file(self, **params):
        return request.env["ir.binary"]._get_image_stream_from(_partner(), "image_256").get_response()

    @api_route("/me/phone", methods=("POST",), rate=(10, 3600))
    def phone(self, body):
        """Two steps: send a code to the old and the new number, then prove both."""
        partner = _customer()
        form = Form(body)
        new = form.phone()
        if form.errors:
            raise invalid(form.errors)
        old = partner.kach_vet_phone
        if new == old:
            raise invalid({"phone": "That is already your number."})
        if _find_by_phone(new):
            raise invalid({"phone": "Already registered."})
        Otp = request.env["kach_vet.otp"].sudo()
        if not body.get("code"):
            check_rate("otp-gap:%s" % new, 1, 60)
            check_rate("otp-phone:%s" % new, 5, 3600)
            for number in filter(None, (old, new)):
                Otp.issue(number)
            return {"ok": True, "sent_to_old": bool(old)}
        checks = [("old_code", old, body.get("old_code"))] if old else []
        checks.append(("code", new, body.get("code")))
        for key, number, code in checks:
            ok, message = Otp.verify(number, code, consume=False)
            if not ok:
                # returned, not raised, so the attempt counter is kept
                return {"ok": False, "field": key, "message": message}
        for _key, number, code in checks:
            Otp.verify(number, code)
        partner.write({"kach_vet_phone": new, "phone": new})
        request.env["kach_vet.audit"].sudo()._kach_vet_log("phone_changed", partner)
        return {"ok": True, "phone": new}

    # ------------------------------------------------------------------ preferences and consent
    @api_route("/me/preferences", methods=("GET", "PATCH"))
    def preferences(self, body):
        partner = _partner()
        if request.httprequest.method == "PATCH":
            vals = {}
            notifications = body.get("notifications") if isinstance(body.get("notifications"), dict) else {}
            for topic in TOPICS:
                channels = notifications.get(topic)
                for channel in CHANNELS:
                    if isinstance(channels, dict) and isinstance(channels.get(channel), bool):
                        vals["%s_%s" % (topic, channel)] = channels[channel]
            extras = body.get("extras") if isinstance(body.get("extras"), dict) else {}
            vals.update({key: extras[key] for key in EXTRAS if isinstance(extras.get(key), bool)})
            quiet = body.get("quiet") if isinstance(body.get("quiet"), dict) else {}
            for key, name in (("on", "quiet_on"), ("case_bypass", "case_bypass")):
                if isinstance(quiet.get(key), bool):
                    vals[name] = quiet[key]
            for key in ("start", "end"):
                if key in quiet:
                    value = _hours(quiet[key])
                    if value is None:
                        raise invalid({key: "Enter a time like 21:00."})
                    vals["quiet_%s" % key] = value
            if vals:
                partner._kach_vet_preference(create=True).write(vals)
        return ser_preferences(partner)

    @api_route("/me/consents", methods=("POST",), rate=(30, 3600))
    def consents(self, body):
        partner = _partner()
        if body.get("accept_policy") is True:
            for kind in ("terms", "privacy"):
                partner._kach_vet_record_consent(kind, True, client_ip())
            return {"needs_consent": False}
        if body.get("type") not in ("marketing", "analytics") or not isinstance(body.get("granted"), bool):
            raise invalid({"type": "Choose what to change."})
        partner._kach_vet_record_consent(body["type"], body["granted"], client_ip())
        return ser_preferences(partner)

    # ------------------------------------------------------------------ devices
    @api_route("/me/sessions")
    def sessions(self, body):
        current = _current_device()
        rows = request.env["kach_vet.device"].sudo().search(  # sudo: the caller's own rows
            [("user_id", "=", request.env.uid), ("revoked", "=", False),
             ("expires_at", ">", fields.Datetime.now())])
        return [{"id": d.id, "name": d.name, "platform": d.platform, "last_seen": d.last_seen,
                 "current": d == current} for d in rows]

    @api_route("/me/sessions/<int:device_id>", methods=("DELETE",))
    def end_session(self, body, device_id):
        device = request.env["kach_vet.device"].sudo().search(
            [("id", "=", device_id), ("user_id", "=", request.env.uid)])
        if not device:
            raise not_found()
        current = device == _current_device()
        device.revoke()
        if current and not request.httprequest.headers.get("Authorization"):
            request.session.logout(keep_db=True)
        return {"ok": True, "signed_out": current}

    # ------------------------------------------------------------------ recently deleted
    @api_route("/me/deleted")
    def deleted(self, body):
        since = fields.Datetime.now() - timedelta(days=RESTORE_DAYS)
        items = []
        for kind, model in (("animal", "kach_vet.animal"), ("farm", "kach_vet.farm")):
            rows = request.env[model].with_context(active_test=False).search(
                [("partner_id", "=", request.env.user.partner_id.id), ("active", "=", False),
                 ("deleted_on", ">=", since)])
            items += [{"kind": kind, "id": r.id, "name": r.name, "deleted_on": r.deleted_on,
                       "until": r.deleted_on + timedelta(days=RESTORE_DAYS)} for r in rows]
        return sorted(items, key=lambda i: i["deleted_on"], reverse=True)

    # ------------------------------------------------------------------ export
    @api_route("/me/export", methods=("GET", "POST"), rate=(30, 3600))
    def export(self, body):
        partner = _partner()
        Request = request.env["kach_vet.data.request"].sudo()  # sudo: scoped to the caller below
        mine = [("partner_id", "=", partner.id), ("kind", "=", "export")]
        if request.httprequest.method == "POST":
            day_ago = fields.Datetime.now() - timedelta(days=1)
            if not Request.search_count(mine + ["|", ("state", "=", "pending"),
                                                "&", ("state", "=", "done"), ("create_date", ">", day_ago)]):
                Request.create({"partner_id": partner.id, "kind": "export"})
                request.env["kach_vet.audit"].sudo()._kach_vet_log("export_requested", partner)
                request.env.ref("kach_vet.cron_data_requests").sudo()._trigger()
        return {"export": ser_export(Request.search(mine, limit=1))}

    @http.route("/app/export/<int:attachment_id>", type="http", auth="public", methods=["GET"])
    @signed_in_file
    def export_file(self, attachment_id, **params):
        record = request.env["kach_vet.data.request"].sudo().search(
            [("partner_id", "=", request.env.user.partner_id.id), ("kind", "=", "export"),
             ("attachment_ids", "in", [attachment_id])], limit=1)
        attachment = record.attachment_ids.filtered(lambda a: a.id == attachment_id)
        if not attachment:
            return request.not_found()
        request.env["kach_vet.audit"].sudo()._kach_vet_log("export_downloaded", record)
        return request.env["ir.binary"]._get_stream_from(attachment).get_response(as_attachment=True)

    # ------------------------------------------------------------------ account deletion
    @api_route("/me/delete-request", methods=("GET", "POST"), rate=(20, 3600))
    def delete_request(self, body):
        partner = _customer()
        Request = request.env["kach_vet.data.request"].sudo()
        cases, farms = Request._kach_vet_blockers(partner)
        state = {
            "cases": [{"id": c.id, "name": c.name, "subject": c.subject or None} for c in cases],
            "farms": [{"id": f.id, "name": f.name} for f in farms],
            "phone": partner.kach_vet_phone or None, "grace_days": 30,
        }
        if request.httprequest.method == "GET":
            return state
        if cases or farms:
            raise ApiError(409, "conflict", "Close your open cases and remove other farm members first.")
        if not partner.kach_vet_phone:
            raise ApiError(422, "business_rule", "Add a phone number first, or ask KPRL support to delete the account.")
        Otp = request.env["kach_vet.otp"].sudo()
        if not body.get("code"):
            check_rate("otp-gap:%s" % partner.kach_vet_phone, 1, 60)
            check_rate("otp-phone:%s" % partner.kach_vet_phone, 5, 3600)
            Otp.issue(partner.kach_vet_phone)
            return dict(state, code_sent=True)
        ok, message = Otp.verify(partner.kach_vet_phone, body.get("code"))
        if not ok:
            return {"ok": False, "message": message}
        record = Request.create({"partner_id": partner.id, "kind": "delete"})
        request.env["kach_vet.audit"].sudo()._kach_vet_log("deletion_requested", partner)
        # every session ends; signing in again during the grace period cancels the request
        request.env["kach_vet.device"].sudo().search(
            [("user_id", "=", request.env.uid), ("revoked", "=", False)]).revoke()
        request.session.logout(keep_db=True)
        return {"ok": True, "due": record.due_at}
