"""One Bonus Engine run per period.

Runs BEFORE the module is reloaded, so the new uniqueness constraint never sees
the duplicates. For each period with several runs it keeps one:
  1. a Finalized run (the newest of them), else
  2. the most recently created run;
every many2one that points at a discarded run is moved to the kept run, then
the discarded runs are deleted. Payouts are keyed by employee and period, so no
payout is removed.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute("""
        SELECT period_id, array_agg(id ORDER BY (state = 'finalized') DESC,
                                    create_date DESC, id DESC)
          FROM kprl_bonus_engine
         GROUP BY period_id
        HAVING count(*) > 1
    """)
    groups = cr.fetchall()
    if not groups:
        return
    cr.execute("""
        SELECT m.model, f.name
          FROM ir_model_fields f JOIN ir_model m ON m.id = f.model_id
         WHERE f.relation = 'kprl.bonus.engine' AND f.ttype = 'many2one'
           AND f.store AND f.name != 'id'
    """)
    refs = [(m.replace('.', '_'), n) for m, n in cr.fetchall()
            if m != 'kprl.bonus.engine']
    for period_id, ids in groups:
        keep, drop = ids[0], ids[1:]
        for table, col in refs:
            cr.execute('UPDATE "%s" SET "%s" = %%s WHERE "%s" = ANY(%%s)'
                       % (table, col, col), (keep, drop))
        cr.execute('DELETE FROM kprl_bonus_engine WHERE id = ANY(%s)', (drop,))
        _logger.warning('Bonus Engine: period %s kept run %s, removed duplicate run(s) %s',
                        period_id, keep, drop)
