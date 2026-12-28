"""Articles published before versioning stay visible: freeze each as version 1."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["kach_vet.article"].search([("state", "=", "published"), ("version_id", "=", False)])._kach_vet_publish()
