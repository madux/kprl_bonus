"""Usage events sent by the apps (plan "POST /events (batch, max 50)").

Searches and product or article views are logged by their own endpoints; this takes what only the
client knows. Nothing is stored without analytics consent.
"""
import re

from odoo import http
from odoo.http import request

from .base import api_route, invalid

MAX_BATCH = 50
CLIENT_TYPES = {"screen_view", "app_open"}
# a route pattern such as /animals/:id, never an address with a record id or typed text in it
SCREEN = re.compile(r"^/(?:(?:[a-z][a-z-]*|:[a-zA-Z_]+)(?:/|$))*$")


class EventController(http.Controller):

    @api_route("/events", methods=("POST",), rate=(30, 60))
    def events(self, body):
        items = body.get("events")
        if not isinstance(items, list) or len(items) > MAX_BATCH:
            raise invalid({"events": "Send a list of at most %s events." % MAX_BATCH})
        partner = request.env.user.partner_id.sudo()  # sudo: the caller's own consent and state
        if not partner._kach_vet_consented("analytics"):
            return {"accepted": 0}
        platform = "mobile" if request.httprequest.headers.get("Authorization") else "web"
        rows = []
        for item in items:
            if not isinstance(item, dict) or item.get("type") not in CLIENT_TYPES:
                continue
            screen = item.get("screen")
            if item["type"] == "screen_view" and not (
                    isinstance(screen, str) and len(screen) <= 80 and SCREEN.match(screen)):
                continue
            rows.append({"event_type": item["type"], "screen": screen if item["type"] == "screen_view" else False,
                         "partner_id": partner.id, "state_id": partner.state_id.id, "platform": platform})
        request.env["kach_vet.event"].sudo().create(rows)  # sudo: the app's usage log
        return {"accepted": len(rows)}
