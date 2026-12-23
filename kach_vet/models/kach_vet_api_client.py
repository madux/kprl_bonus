import hashlib
import hmac
import secrets

from odoo import _, api, fields, models


def _hash(key):
    return hashlib.sha256(key.encode()).hexdigest()


class KachVetApiClient(models.Model):
    """A backend service (the app's secure API layer) allowed to call /kach_vet/api/v1."""
    _name = "kach_vet.api.client"
    _description = "API client"

    name = fields.Char(required=True)
    key_prefix = fields.Char(readonly=True, copy=False)
    key_hash = fields.Char(readonly=True, copy=False, groups="base.group_system")
    allowed_ips = fields.Char("Allowed IPs", help="Comma-separated. Empty = any address.")
    last_used = fields.Datetime(readonly=True, copy=False)
    active = fields.Boolean(default=True)

    def action_generate_key(self):
        self.ensure_one()
        key = "kv_" + secrets.token_urlsafe(32)
        self.sudo().write({"key_hash": _hash(key), "key_prefix": key[:10]})
        wiz = self.env["kach_vet.api.key.wizard"].create({"client_id": self.id, "key": key})
        return {"type": "ir.actions.act_window", "res_model": wiz._name, "res_id": wiz.id, "view_mode": "form",
                "target": "new", "name": _("New API key")}

    @api.model
    def _kach_vet_authenticate(self, key, ip=None):
        if not key or not key.startswith("kv_"):
            return self.browse()
        client = self.sudo().search([("key_prefix", "=", key[:10]), ("active", "=", True)], limit=1)
        if not client or not client.key_hash or not hmac.compare_digest(client.key_hash, _hash(key)):
            return self.browse()
        if client.allowed_ips and ip not in [x.strip() for x in client.allowed_ips.split(",")]:
            return self.browse()
        client.last_used = fields.Datetime.now()
        return client


class KachVetApiKeyWizard(models.TransientModel):
    _name = "kach_vet.api.key.wizard"
    _description = "Show a new API key once"

    client_id = fields.Many2one("kach_vet.api.client", readonly=True)
    key = fields.Char(readonly=True)
