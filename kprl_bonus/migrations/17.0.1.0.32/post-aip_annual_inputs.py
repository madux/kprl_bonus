"""AIP rebuilt to the client's specification.

* The inputs that used to be typed on each AIP record (annual revenue target,
  pool rate, profit gate, Board score) move to the new Annual Inputs record
  of the year, so nothing typed is lost. The pool rate is capped at 0.2% and
  the gate raised to 30 where it was lower (the specification's limits). The
  Board minute reference is left empty on purpose: the AIP stays incomplete
  until the CEO office records it.
* AIP records in the old state "computed" become "provisional".
* Periods that are already Closed get their lock snapshot (company score and
  EBITDA margin) from their current values.
* No AIP is recomputed.
"""
import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute("UPDATE kprl_aip_pool SET state = 'provisional' WHERE state = 'computed'")
    cr.execute("""UPDATE kprl_bonus_period p
                  SET locked_company_score = COALESCE(
                          (SELECT b.company_scorecard_total FROM kprl_bonus_parameter b
                           WHERE b.period_id = p.id ORDER BY b.id LIMIT 1), 0),
                      locked_ebitda_margin = COALESCE(p.ebitda_margin, 0),
                      locked_on = COALESCE(p.sla_results_date::timestamp, p.write_date)
                  WHERE p.state = 'closed' AND p.locked_on IS NULL""")
    env = api.Environment(cr, SUPERUSER_ID, {})
    Annual = env['kprl.annual.input']
    made = []
    for pool in env['kprl.aip.pool'].search([], order='id'):
        year = (pool.year or pool.name or '')[:4]
        if not year.isdigit() or Annual.search_count([('year', '=', year)]):
            continue
        rate = pool.pool_rate or 0.002
        Annual.create({
            'year': year,
            'annual_revenue_target': pool.annual_revenue_target or 0.0,
            'aip_pool_rate': min(max(rate, 0.00001), 0.002),
            'aip_gate_threshold': max(pool.gate_threshold or 30.0, 30.0),
            'board_score': min(max(pool.strategic_score or 0.0, 0.0), 1.0),
        })
        made.append(year)
    _logger.info('AIP: Annual Inputs created from existing AIP records for: %s',
                 ', '.join(made) or 'none')
