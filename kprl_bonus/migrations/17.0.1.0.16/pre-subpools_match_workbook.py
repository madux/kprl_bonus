"""Workbook sub-pools are OPM, SEN-MGT, OPS-SUP only (no Sales / AIP sub-pool,
no code column). Rename, detach and delete the extras, drop the code columns."""


def _has_col(cr, table, col):
    cr.execute("SELECT 1 FROM information_schema.columns WHERE table_name=%s AND column_name=%s",
               (table, col))
    return bool(cr.fetchone())


def migrate(cr, version):
    if _has_col(cr, "kprl_subpool", "code"):
        for code, name in (("OPM", "OPM"), ("SENMGT", "SEN-MGT"), ("OPSSUP", "OPS-SUP")):
            cr.execute("UPDATE kprl_subpool SET name=%s WHERE code=%s", (name, code))
        cr.execute("SELECT id FROM kprl_subpool WHERE code IN ('SALES','AIP')")
        ids = [r[0] for r in cr.fetchall()]
        if ids:
            ids = tuple(ids)
            cr.execute("UPDATE kprl_grade SET subpool_id=NULL WHERE subpool_id IN %s", (ids,))
            cr.execute("UPDATE kprl_employee SET subpool_id=NULL WHERE subpool_id IN %s", (ids,))
            if _has_col(cr, "kprl_bonus_payout", "subpool_id"):
                cr.execute("UPDATE kprl_bonus_payout SET subpool_id=NULL WHERE subpool_id IN %s", (ids,))
            cr.execute("DELETE FROM ir_model_data WHERE model='kprl.subpool' AND res_id IN %s", (ids,))
            cr.execute("DELETE FROM kprl_subpool WHERE id IN %s", (ids,))
        cr.execute("ALTER TABLE kprl_subpool DROP COLUMN code")
    if _has_col(cr, "kprl_employee", "subpool_code"):
        cr.execute("ALTER TABLE kprl_employee DROP COLUMN subpool_code")
