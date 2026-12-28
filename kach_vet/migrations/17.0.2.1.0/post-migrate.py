from odoo import SUPERUSER_ID, api

# Template ceilings used only to ask "that's heavy, save anyway?". To be confirmed by KPRL's vet.
# The goat figure is from the design document; the others are generous estimates.
WEIGHT_MAX = {"cattle": 1200, "pig": 350, "goat": 120, "sheep": 160, "dog": 90, "cat": 10, "rabbit": 10, "poultry": 20}


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    for species in env["kach_vet.species"].with_context(active_test=False).search([]):
        if not species.weight_max and species.code in WEIGHT_MAX:
            species.weight_max = WEIGHT_MAX[species.code]

    cr.execute("""SELECT 1 FROM information_schema.columns WHERE table_name = 'kach_vet_animal' AND column_name = 'allergies_legacy'""")
    if cr.fetchone():
        cr.execute("SELECT id, allergies_legacy FROM kach_vet_animal WHERE coalesce(trim(allergies_legacy), '') != ''")
        env["kach_vet.allergy"].create([{"animal_id": animal_id, "substance": text.strip()[:80],
                                         "reaction": text.strip()[80:280] or False} for animal_id, text in cr.fetchall()])
        # the old column is left in place so nothing typed is lost
    _farms_to_units(env)


def _farms_to_units(env):
    cr = env.cr
    cr.execute("SELECT to_regclass('kach_vet_farm_legacy')")
    if not cr.fetchone()[0]:
        return
    cr.execute("""SELECT id, name, species_id, breed_id, production_stage, placement_date, headcount_initial
                    FROM kach_vet_farm_legacy WHERE species_id IS NOT NULL""")
    for farm_id, name, species_id, breed_id, stage, placed, count in cr.fetchall():
        farm = env["kach_vet.farm"].browse(farm_id).exists()
        if not farm or farm.unit_ids:
            continue
        unit = env["kach_vet.unit"].create({
            "farm_id": farm_id, "name": name, "species_id": species_id, "breed_id": breed_id,
            "production_stage": stage, "start_date": placed, "age_at_start_days": 0,
            "initial_count": min(max(count or 0, 0), 500000)})
        for model in ("kach_vet.health.record", "kach_vet.reminder", "kach_vet.consultation"):
            env[model].search([("farm_id", "=", farm_id), ("animal_id", "=", False)]).write({"unit_id": unit.id})
    # kach_vet_farm_legacy is left in place as a record of the old values
