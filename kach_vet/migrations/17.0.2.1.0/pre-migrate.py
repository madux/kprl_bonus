def migrate(cr, version):
    """animal.allergies becomes computed from kach_vet.allergy: keep the typed text before the upgrade recomputes it."""
    cr.execute("""SELECT 1 FROM information_schema.columns WHERE table_name = 'kach_vet_animal' AND column_name = 'allergies'""")
    if cr.fetchone():
        cr.execute("ALTER TABLE kach_vet_animal RENAME COLUMN allergies TO allergies_legacy")
    _keep_farm_flock_columns(cr)


def _keep_farm_flock_columns(cr):
    """Each farm's flock data moves to kach_vet.unit: copy it before the upgrade recomputes or drops the columns."""
    cr.execute("""SELECT 1 FROM information_schema.columns WHERE table_name = 'kach_vet_farm' AND column_name = 'placement_date'""")
    if cr.fetchone():
        cr.execute("""CREATE TABLE IF NOT EXISTS kach_vet_farm_legacy AS
                      SELECT id, name, species_id, breed_id, production_stage, placement_date, headcount_initial
                        FROM kach_vet_farm""")
