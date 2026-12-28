"""Fill "happy to be contacted" from the latest marketing consent already on record."""


def migrate(cr, version):
    cr.execute("""
        UPDATE res_partner p SET kach_vet_contact_ok = c.granted
          FROM (SELECT DISTINCT ON (partner_id) partner_id, granted FROM kach_vet_consent
                 WHERE consent_type = 'marketing' ORDER BY partner_id, id DESC) c
         WHERE p.id = c.partner_id
    """)
