"""GET /sync?since= : what changed in the caller's own lists (plan "Offline sync").

Ids of everything the caller can see are returned with each change, so the client drops what has gone
without the server keeping a list of deletions.
"""
from datetime import timedelta

from odoo import fields, http
from odoo.http import request

from .base import api_route, invalid

LIMIT = 100
OVERLAP = timedelta(minutes=2)


class SyncController(http.Controller):

    @api_route("/sync", rate=(60, 3600))
    def sync(self, body, **params):
        me = request.env.user.partner_id
        since = False
        if params.get("since"):
            try:
                # write_date is when a transaction started, not when it was saved: look back a little
                since = fields.Datetime.to_datetime(str(params["since"]).replace("T", " ")[:19]) - OVERLAP
            except ValueError:
                raise invalid({"since": "Send the server_time of the last answer."})
        now = fields.Datetime.now()
        Animal = request.env["kach_vet.animal"]
        farms = request.env["kach_vet.farm"].search(
            ["|", ("partner_id", "=", me.id), ("member_partner_ids", "in", me.id)], limit=LIMIT)
        units = farms.unit_ids
        animals = Animal.search([("partner_id", "=", me.id), ("status", "=", "active")], limit=LIMIT)
        owned = [
            ("kach_vet.animal", [("partner_id", "=", me.id)]),
            ("kach_vet.farm", [("id", "in", farms.ids)]),
            ("kach_vet.unit", [("farm_id", "in", farms.ids)]),
            ("kach_vet.farm.record", [("unit_id", "in", units.ids)]),
            ("kach_vet.health.record", ["|", ("animal_id", "in", animals.ids), ("farm_id", "in", farms.ids)]),
            ("kach_vet.reminder", [("partner_id", "=", me.id)]),
            ("kach_vet.consultation", [("partner_id", "=", me.id)]),
        ]
        gone = [("animals", r.id) for r in Animal.with_context(active_test=False).search(
            [("partner_id", "=", me.id), "|", ("active", "=", False), ("status", "!=", "active")], limit=LIMIT)]
        # sudo: only asks "did anything change"; every domain above is limited to the caller's own records
        changed = not since or any(
            request.env[model].sudo().with_context(active_test=False).search_count(
                domain + [("write_date", ">=", since)], limit=1) for model, domain in owned)
        return {
            "server_time": now, "changed": bool(changed), "gone": gone,
            "animals": animals.ids, "farms": farms.ids, "units": units.ids,
            "species": sorted(set(animals.species_id.ids + units.species_id.ids)),
        }
