from odoo import http
from odoo.http import request

from .base import api_route

APP_VERSION = "1.0.0"


def settings_value(key, default=""):
    # sudo: these parameters are public app settings; only the listed keys are ever returned
    return request.env["ir.config_parameter"].sudo().get_param("kach_vet.%s" % key, default)


DISCLAIMER = "This information is for guidance only and does not replace advice from a veterinarian."


class ReferenceController(http.Controller):

    @api_route("/health", auth="public", rate=(600, 60))
    def health(self, body):
        return {"status": "ok"}

    @api_route("/config", auth="public")
    def config(self, body):
        species = request.env["kach_vet.species"].sudo().search([])  # sudo: public reference list
        return {
            "min_app_version": settings_value("min_app_version", APP_VERSION),
            "support_phone": settings_value("support_phone") or None,
            "support_whatsapp": settings_value("support_whatsapp") or None,
            "support_email": settings_value("support_email") or None,
            "terms_url": settings_value("terms_url") or None,
            "privacy_url": settings_value("privacy_url") or None,
            "about_url": settings_value("about_url") or None,
            "app_version": APP_VERSION,
            # visitors see the button too, and sign in to use it
            "assistant": bool(settings_value("ai_mode") == "everyone" and settings_value("ai_key")),
            "policy_version": settings_value("policy_version", "1.0"),
            "vet_hours": settings_value("vet_hours", "Mon-Sat, 8 am-6 pm"),
            "sales_phone": settings_value("sales_phone") or None,
            "disclaimer": settings_value("product_disclaimer", DISCLAIMER),
            "species": [{"id": s.id, "name": s.name, "code": s.code, "kind": s.kind} for s in species],
        }
