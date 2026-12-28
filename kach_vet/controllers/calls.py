"""Calls. Each one is found by who is on it first; then sudo() does the work, as Odoo's own call routes do."""
from datetime import timedelta

from odoo import _, fields, http
from odoo.addons.mail.models.discuss.mail_guest import add_guest_to_context
from odoo.http import request

from ..models.kach_vet_call import JOIN_EARLY_MINUTES, KINDS, LIVE, KachVetCallBusy
from ..models.kach_vet_consultation import OPEN
from .base import ApiError, api_route, invalid, not_found
from .consultations import _allowed

MAX_SIGNALS = 60
SIGNAL_LENGTH = 65536


def _guest():
    return request.env["mail.guest"]._get_guest_from_context()


def _mine(call_id, live=True):
    """(call, is the caller its professional, the guest when a phone's browser is asking)."""
    call = request.env["kach_vet.call"].sudo().search([("id", "=", call_id)])
    user = request.env.user
    if call and not user._is_public():
        if call.employee_id.user_id == user:
            return _still(call, live), True, None
        if call.partner_id == user.partner_id:
            return _still(call, live), False, None
    guest = _guest()
    if call and guest:
        if call.pro_guest_id == guest:
            return _still(call, live), True, guest
        if call.guest_id == guest:
            return _still(call, live), False, guest
    raise not_found()


def _still(call, live):
    call._kach_vet_refresh()
    if live and call.state not in LIVE:
        raise ApiError(409, "conflict", _("This call has ended."))
    return call


def _expecting(user):
    """Could a call come in soon? The phone app asks often only while this is true."""
    now = fields.Datetime.now()
    partner = user.partner_id
    Case, Appointment = request.env["kach_vet.consultation"].sudo(), request.env["kach_vet.appointment"].sudo()
    mine = ["|", ("partner_id", "=", partner.id), ("vet_id.user_id", "=", user.id)]
    return bool(Case.search_count(mine + [("calls_enabled", "=", True), ("state", "in", OPEN)], limit=1)
                or Appointment.search_count(mine + [
                    ("kind", "=", "video"), ("state", "=", "booked"), ("end", ">=", now),
                    ("start", "<=", now + timedelta(minutes=JOIN_EARLY_MINUTES))], limit=1))


class KachVetCallApi(http.Controller):

    @api_route("/calls", methods=("POST",), rate=(20, 600))
    def start(self, body, **params):
        kind = body.get("kind")
        if kind not in dict(KINDS):
            raise invalid({"kind": _("Choose a voice or a video call.")})
        user = request.env.user
        case = appointment = None
        if isinstance(body.get("case_id"), int):
            case = request.env["kach_vet.consultation"].sudo().search([
                ("id", "=", body["case_id"]), ("state", "!=", "draft"),
                "|", ("partner_id", "=", user.partner_id.id), ("vet_id.user_id", "=", user.id)])
            if not case:
                raise not_found()
            partner, employee, allowed = case.partner_id, case.vet_id, case._kach_vet_can_call()
        else:
            appointment = request.env["kach_vet.appointment"].sudo().search([
                ("id", "=", body["appointment_id"] if isinstance(body.get("appointment_id"), int) else 0),
                "|", ("partner_id", "=", user.partner_id.id), ("vet_id.user_id", "=", user.id)])
            if not appointment:
                raise not_found()
            partner, employee, allowed = appointment.partner_id, appointment.vet_id, appointment._kach_vet_can_join()
            case = appointment.consultation_id
        if not allowed:
            raise ApiError(409, "conflict", _("Calls are not open here now. Reload to see the latest."))
        if partner == employee.user_id.partner_id:
            raise ApiError(422, "business_rule", _("You cannot call yourself."))
        by_customer = partner == user.partner_id
        if by_customer:
            _allowed()
        try:
            call = request.env["kach_vet.call"]._kach_vet_start(kind, by_customer, partner, employee, case, appointment)
        except KachVetCallBusy:
            raise ApiError(409, "busy", _("%s is on another call. Try again in a few minutes.")
                           % (employee.name if by_customer else partner.name))
        return call._kach_vet_payload(not by_customer), 201

    @api_route("/calls/current")
    def current(self, body, **params):
        """The call that is ringing or open for this person, if any."""
        user = request.env.user
        call = request.env["kach_vet.call"]._kach_vet_live_for(
            user.partner_id, user.employee_id.sudo() if user._is_internal() else None)[:1]
        return {"call": call._kach_vet_payload(call.employee_id.user_id == user) if call else None,
                "expecting": bool(call) or _expecting(user)}

    @api_route("/calls/<int:call_id>", auth="optional", rate=(240, 60))
    @add_guest_to_context
    def detail(self, body, call_id, **params):
        call, pro, _guest_ = _mine(call_id, live=False)
        return call._kach_vet_payload(pro)

    @api_route("/calls/<int:call_id>/join", methods=("POST",), auth="optional", rate=(30, 60))
    @add_guest_to_context
    def join(self, body, call_id, **params):
        call, pro, guest = _mine(call_id)
        return call._kach_vet_join(pro, guest)

    @api_route("/calls/<int:call_id>/signal", methods=("POST",), auth="optional", rate=(600, 60))
    @add_guest_to_context
    def signal(self, body, call_id, **params):
        """Pass connection details to the other side, through Odoo's call session."""
        call, pro, _guest_ = _mine(call_id)
        messages = body.get("messages")
        if not isinstance(messages, list) or len(messages) > MAX_SIGNALS or not all(
                isinstance(m, str) and len(m) <= SIGNAL_LENGTH for m in messages):
            raise invalid({"messages": _("This cannot be sent.")})
        own, peer = self._session(call, pro, body), call._kach_vet_session(not pro)
        if peer:
            own._notify_peers([([peer.id], message) for message in messages])
        return {"peer": peer.id or None}

    @api_route("/calls/<int:call_id>/ping", methods=("POST",), auth="optional", rate=(120, 60))
    @add_guest_to_context
    def ping(self, body, call_id, **params):
        """Keeps Odoo's session open; without it the session ends after 75 seconds."""
        call, pro, _guest_ = _mine(call_id)
        self._session(call, pro, body).write(
            {"is_muted": body.get("muted") is True, "is_camera_on": body.get("camera") is True})
        return call._kach_vet_payload(pro)

    def _session(self, call, pro, body):
        session = call._kach_vet_session(pro)
        if not session or session.id != body.get("session_id"):
            raise ApiError(409, "moved", _("This call was opened on another device."))
        return session

    @api_route("/calls/<int:call_id>/end", methods=("POST",), auth="optional")
    @add_guest_to_context
    def end(self, body, call_id, **params):
        call, pro, _guest_ = _mine(call_id, live=False)
        # hanging up on a call that rings for you is declining it
        call._kach_vet_end("declined" if pro == call.by_customer else "missed")
        return call._kach_vet_payload(pro)

    @api_route("/calls/<int:call_id>/link", methods=("POST",), rate=(20, 600))
    def link(self, body, call_id, **params):
        """A one-time address that opens this call in the phone's browser, where the app itself cannot hold it."""
        call, pro, _guest_ = _mine(call_id)
        return {"url": "%s/app/call-link/%s/%s" % (request.httprequest.host_url.rstrip("/"), call.id, call._kach_vet_make_link(pro))}

    @http.route("/app/call-link/<int:call_id>/<string:token>", type="http", auth="public", methods=["GET"], sitemap=False)
    def open_link(self, call_id, token):
        call = request.env["kach_vet.call"].sudo().browse(call_id).exists()
        guest = call._kach_vet_use_link(token) if call else None
        if guest:
            guest._set_auth_cookie()
        response = request.redirect("/app/call/%s" % call_id)
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response
