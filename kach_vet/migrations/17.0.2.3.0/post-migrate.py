"""Products approved before versioning stay visible: freeze each as version 1."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    Product = env["product.template"].with_context(active_test=False)
    Product.search([("kach_vet_is_vet_product", "=", True), ("kach_vet_state", "=", "approved"),
                    ("kach_vet_version_id", "=", False)])._kach_vet_publish()
