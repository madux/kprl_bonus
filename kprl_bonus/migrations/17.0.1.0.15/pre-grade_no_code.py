"""The workbook has no grade code: rename grades to the workbook's names
(hyphen, not em dash) and drop the code columns/constraint."""


def migrate(cr, version):
    cr.execute("UPDATE kprl_grade SET name = REPLACE(REPLACE(name, '\u2014', '-'), '\u2013', '-') "
               "WHERE name LIKE %s OR name LIKE %s", ('%\u2014%', '%\u2013%'))
    cr.execute("ALTER TABLE kprl_grade DROP CONSTRAINT IF EXISTS kprl_grade_code_unique")
    for table, col in (("kprl_grade", "code"), ("kprl_employee", "grade_code"),
                       ("kprl_bonus_payout_report", "grade_code")):
        cr.execute("SELECT 1 FROM information_schema.columns WHERE table_name=%s AND column_name=%s",
                   (table, col))
        if cr.fetchone():
            cr.execute('ALTER TABLE "%s" DROP COLUMN "%s"' % (table, col))
