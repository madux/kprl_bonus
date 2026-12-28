"""Booking appointments. The work is done with sudo, on records filtered to the caller's own."""
import secrets
from datetime import timedelta

import psycopg2

from odoo import _, fields, http
from odoo.http import request

from ..models.kach_vet_appointment import HOLD_MINUTES, NOTICE_HOURS, TAKEN, TYPES
from .base import ApiError, api_route, invalid, not_found, signed_in_file
from .shop import _id, _param, _partner, _provider, _start_payment, kobo


def _product():
    return request.env.ref("kach_vet.product_kach_vet_appointment").sudo()


def _fee(kind):
    return float(_param("fee_%s" % kind, 0) or 0)


def _fee_kobo(kind, partner):
    """What the customer pays for this type, tax included. 0: free."""
    fee = _fee(kind)
    return kobo(_product()._kach_vet_with_tax(fee, partner)) if fee > 0 else 0


def _mine(appointment_id):
    found = request.env["kach_vet.appointment"].sudo().search(
        [("id", "=", appointment_id), ("partner_id", "=", _partner().id)])
    if not found:
        raise not_found()
    return found


def _case(case_id):
    if not case_id:
        return request.env["kach_vet.consultation"].sudo()
    case = request.env["kach_vet.consultation"].sudo().search(
        [("id", "=", case_id), ("partner_id", "=", _partner().id), ("state", "!=", "draft")])
    if not case:
        raise not_found()
    return case


def _farms():
    return request.env["kach_vet.farm"].sudo().search([("partner_id", "=", _partner().id)])


def _open_slots(case):
    """Times that can still be booked: the case's professional first, everyone if they have none."""
    Slot = request.env["kach_vet.slot"].sudo()
    domain = [("closed", "=", False), ("start", ">=", fields.Datetime.now() + timedelta(hours=NOTICE_HOURS)),
              ("employee_id.active", "=", True), ("employee_id.kach_vet_is_vet", "=", True)]
    taken = request.env["kach_vet.appointment"].sudo().search(
        [("state", "in", TAKEN), ("start", ">", fields.Datetime.now())]).slot_id.ids
    domain.append(("id", "not in", taken))
    if case.vet_id:
        theirs = Slot.search(domain + [("employee_id", "=", case.vet_id.id)], limit=500)
        if theirs:
            return theirs, case.vet_id
    return Slot.search(domain, limit=500), None


def _kinds(slot, farm):
    kinds = [k for k, _label in TYPES if slot[k]]
    if "visit" in kinds and not (farm and farm.state_id in slot.employee_id.kach_vet_visit_state_ids):
        kinds.remove("visit")
    return kinds


def ser_appointment(rec):
    paid = bool(rec.paid_on)
    amount = rec.order_id.amount_total
    invoice = rec.order_id.invoice_ids.filtered(lambda m: m.state == "posted" and m.move_type == "out_invoice")[:1]
    now = fields.Datetime.now()
    return {
        "id": rec.id, "type": rec.kind, "type_label": rec._kach_vet_kind_label(), "start": rec.start, "end": rec.end,
        "status": rec.state, "status_label": dict(rec._fields["state"].selection)[rec.state],
        "vet": rec.vet_id.name, "farm": rec.farm_id.name or None, "note": rec.note or None,
        "case_id": rec.consultation_id.id or None, "fee_kobo": kobo(amount) if rec.order_id else 0, "paid": paid,
        "phone": rec.partner_id.phone or rec.partner_id.mobile or None,
        "hold_until": rec.hold_until or None,
        "can_pay": rec.state == "pending", "can_join": rec._kach_vet_can_join(),
        "can_cancel": rec.state == "pending" or (rec.state == "booked" and rec.start - now >= timedelta(hours=NOTICE_HOURS)),
        "refund_due": rec.refund_due,
        "invoice_url": "/app/appointment-invoice/%s" % rec.id if invoice else None,
    }


def _pay(rec):
    base = request.httprequest.host_url.rstrip("/")
    return _start_payment(rec.order_id, "%s/app/appointments/%s" % (base, rec.id))


class KachVetAppointmentApi(http.Controller):

    @api_route("/appointments/options")
    def options(self, body, **params):
        partner = _partner()
        case = _case(int(params["consultation_id"]) if str(params.get("consultation_id") or "").isdigit() else 0)
        farms = _farms()
        farm = farms.filtered(lambda f: str(f.id) == str(params.get("farm_id"))) or farms.filtered(
            lambda f: f == case.farm_id) or farms[:1]
        slots, only = _open_slots(case)
        return {
            "types": [{"id": k, "label": label, "fee_kobo": _fee_kobo(k, partner)} for k, label in TYPES],
            "farms": [{"id": f.id, "name": f.name, "state": f.state_id.name or None} for f in farms],
            "farm_id": farm.id or None,
            "slots": [{"id": s.id, "start": s.start, "end": s.end, "vet": s.employee_id.name, "types": kinds}
                      for s in slots for kinds in [_kinds(s, farm)] if kinds],
            "case_vet": only.name if only else None,
            "can_pay": bool(_provider()), "phone": partner.phone or partner.mobile or None,
        }

    @api_route("/appointments")
    def list(self, body, **params):
        found = request.env["kach_vet.appointment"].sudo().search([("partner_id", "=", _partner().id)], limit=100)
        return {"items": [ser_appointment(a) for a in found]}

    @api_route("/appointments", methods=("POST",), rate=(20, 3600), idempotent=True)
    def book(self, body, **params):
        partner = _partner()
        kind = body.get("type")
        if kind not in dict(TYPES):
            raise invalid({"type": _("Choose phone, video or farm visit.")})
        case = _case(_id(body.get("consultation_id")))
        farm = _farms().filtered(lambda f: f.id == body.get("farm_id"))
        if kind == "visit" and not farm:
            raise invalid({"farm_id": _("Choose the farm to visit.")})
        note = str(body.get("note") or "").strip()[:500]
        slots, _only = _open_slots(case)
        slot = slots.filtered(lambda s: s.id == body.get("slot_id"))
        if not slot or kind not in _kinds(slot, farm):
            raise ApiError(409, "conflict", _("That time is no longer available. Choose another."))
        fee = _fee(kind)
        if fee > 0 and not _provider():
            raise ApiError(422, "business_rule", _("Online payment is not set up yet. Contact KPRL."))
        Appointment = request.env["kach_vet.appointment"].sudo()
        try:
            with request.env.cr.savepoint():
                rec = Appointment.create({
                    "partner_id": partner.id, "slot_id": slot.id, "kind": kind, "farm_id": farm.id if kind == "visit" else False,
                    "consultation_id": case.id, "note": note or False, "state": "pending",
                    "hold_until": fields.Datetime.now() + timedelta(minutes=HOLD_MINUTES)})
        except psycopg2.errors.UniqueViolation:
            raise ApiError(409, "conflict", _("That time was just taken. Choose another."))
        pay_url = None
        if fee > 0:
            order = request.env["sale.order"].sudo().create({"partner_id": partner.id, "client_order_ref": secrets.token_hex(3)})
            line = request.env["sale.order.line"].sudo().create(
                {"order_id": order.id, "product_id": _product().id, "product_uom_qty": 1,
                 "name": "%s · %s" % (rec._kach_vet_kind_label(), rec._kach_vet_when())})
            line.price_unit = fee
            rec.order_id = order
            pay_url = _pay(rec)
        else:
            rec._kach_vet_confirm()
        return {"id": rec.id, "pay_url": pay_url}, 201

    @api_route("/appointments/<int:appointment_id>")
    def detail(self, body, appointment_id, **params):
        return ser_appointment(_mine(appointment_id))

    @api_route("/appointments/<int:appointment_id>/verify", methods=("POST",), rate=(60, 3600))
    def verify(self, body, appointment_id, **params):
        rec = _mine(appointment_id)
        if rec.order_id and not rec.paid_on:
            rec.order_id.transaction_ids._kach_vet_verify()
        rec.invalidate_recordset()
        return ser_appointment(rec)

    @api_route("/appointments/<int:appointment_id>/pay", methods=("POST",), rate=(20, 3600))
    def pay(self, body, appointment_id, **params):
        rec = _mine(appointment_id)
        if rec.state != "pending":
            raise ApiError(409, "conflict", _("This has changed. Reload to see the latest."))
        return {"pay_url": _pay(rec)}

    @api_route("/appointments/<int:appointment_id>/cancel", methods=("POST",))
    def cancel(self, body, appointment_id, **params):
        rec = _mine(appointment_id)
        if not ser_appointment(rec)["can_cancel"]:
            raise ApiError(422, "business_rule", _("Appointments can be cancelled up to %s hours before.") % NOTICE_HOURS)
        rec._kach_vet_cancel()
        return ser_appointment(rec)

    @http.route("/app/appointment-invoice/<int:appointment_id>", type="http", auth="public", methods=["GET"])
    @signed_in_file
    def invoice(self, appointment_id):
        rec = request.env["kach_vet.appointment"].sudo().search(
            [("id", "=", appointment_id), ("partner_id", "=", request.env.user.partner_id.id)])
        move = rec.order_id.invoice_ids.filtered(lambda m: m.state == "posted" and m.move_type == "out_invoice")[:1]
        if not move:
            return request.not_found()
        pdf, _type = request.env["ir.actions.report"].sudo()._render_qweb_pdf("account.account_invoices", move.ids)
        return request.make_response(pdf, [
            ("Content-Type", "application/pdf"), ("Content-Length", len(pdf)),
            ("Content-Disposition", http.content_disposition("%s.pdf" % move.name.replace("/", "-")))])
