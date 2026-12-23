"""Option D rollout, step 1: every EXISTING period keeps the rules it was run
with (v31). The new column is created here with 'v31' so Odoo's field default
('option_d', used for NEW periods) is not applied to history."""


def migrate(cr, version):
    _rsm_asm_to_rsm(cr)
    cr.execute("""SELECT 1 FROM information_schema.columns
                  WHERE table_name = 'kprl_bonus_parameter' AND column_name = 'sales_rule_set'""")
    if not cr.fetchone():
        cr.execute("ALTER TABLE kprl_bonus_parameter ADD COLUMN sales_rule_set varchar DEFAULT 'v31'")
        cr.execute("UPDATE kprl_bonus_parameter SET sales_rule_set = 'v31'")


def _rsm_asm_to_rsm(cr):
    """The RSM+ASM role was scrapped: move every row to RSM BEFORE the module
    update removes the selection value (otherwise Odoo cannot load them)."""
    cr.execute("SELECT id FROM kprl_role_parameter WHERE role = 'rsm_asm'")
    old = [r[0] for r in cr.fetchall()]
    cr.execute("SELECT id FROM kprl_role_parameter WHERE role = 'rsm' LIMIT 1")
    row = cr.fetchone()
    if old and row:
        cr.execute("UPDATE kprl_territory_engine_lines SET role_id = %s WHERE role_id = ANY(%s)", (row[0], old))
        cr.execute("DELETE FROM kprl_role_share_lines WHERE role_id = ANY(%s)", (old,))
        cr.execute("DELETE FROM kprl_role_parameter WHERE id = ANY(%s)", (old,))
        cr.execute("DELETE FROM ir_model_data WHERE model = 'kprl.role.parameter' AND res_id = ANY(%s)", (old,))
    for table, col in (('kprl_employee', 'sales_role'), ('kprl_performance_input', 'sales_role'),
                       ('kprl_territory_payout_line', 'role')):
        cr.execute("SELECT 1 FROM information_schema.columns WHERE table_name = %s AND column_name = %s",
                   (table, col))
        if cr.fetchone():
            if table == 'kprl_employee':
                cr.execute("SELECT name, staff_id FROM kprl_employee WHERE sales_role = 'rsm_asm'")
                for name, sid in cr.fetchall():
                    import logging
                    logging.getLogger(__name__).warning('RSM+ASM converted to RSM: %s (%s)', name, sid)
            cr.execute("UPDATE %s SET %s = 'rsm' WHERE %s = 'rsm_asm'" % (table, col, col))
