"""Replace the non-workbook 'Sales (Field Force)' grade with the workbook's
sales-role grades (REFERENCE TABLES J18:J23), keyed by each employee's Sales Role."""
ROLE_GRADE = {
    "gm": "GM SALES & MARKETING", "nsm": "NATIONAL SALES MANAGER",
    "headtech": "HEAD TECHNICAL TEAM", "rsm": "RSM", "rsm_asm": "RSM+ASM", "asm": "ASM",
}


def migrate(cr, version):
    cr.execute("SELECT id FROM kprl_grade WHERE name = %s", ("Sales (Field Force)",))
    old = [r[0] for r in cr.fetchall()]
    if not old:
        return
    for role, gname in ROLE_GRADE.items():
        cr.execute("SELECT id FROM kprl_grade WHERE name = %s", (gname,))
        row = cr.fetchone()
        if row:
            cr.execute("UPDATE kprl_employee SET grade_id = %s WHERE grade_id = ANY(%s) AND sales_role = %s",
                       (row[0], old, role))
    cr.execute("SELECT COUNT(*) FROM kprl_employee WHERE grade_id = ANY(%s)", (old,))
    if not cr.fetchone()[0]:
        cr.execute("SAVEPOINT del_old_grade")
        try:
            cr.execute("DELETE FROM kprl_grade WHERE id = ANY(%s)", (old,))
        except Exception:
            cr.execute("ROLLBACK TO SAVEPOINT del_old_grade")
