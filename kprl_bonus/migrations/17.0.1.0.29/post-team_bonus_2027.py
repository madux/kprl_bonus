"""Team bonus rule changes (CEO/MD decisions of 28 Dec 2026).

* No minimum payment for anyone on a sales track (Track Sales / Ops+Sales),
  in EVERY period: the N20,000 paid to RSMs / ASMs was a mistake.
* From Q3 2026 onward (periods ending on or after 1 Jul 2026): support pool
  split 80 / 20 (senior management / operations support) and sales-track
  staff count at 50% of their points when the pool is shared.
* Earlier periods keep their split and full points (weight 100).
* Bonus Engines of the periods from Q3 2026 that are not finalized are
  recomputed so the stored payouts follow the settings. Approved / paid
  payouts stay frozen. Earlier periods are NOT recomputed here (their rules
  did not change; a recompute would also refresh unrelated stored figures).

Raw SQL on purpose: an approved (locked) Control Panel is updated too.
"""
import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)

NEW_RULES_FROM = '2026-07-01'


def migrate(cr, version):
    cr.execute("UPDATE kprl_bonus_parameter SET floor_for_sales_track = FALSE")
    cr.execute("""UPDATE kprl_bonus_parameter b
                  SET sales_track_weight_pct = 100.0
                  FROM kprl_bonus_period p
                  WHERE p.id = b.period_id AND (p.date_end IS NULL OR p.date_end < %s)""",
               (NEW_RULES_FROM,))
    cr.execute("""UPDATE kprl_bonus_parameter b
                  SET sales_track_weight_pct = 50.0, senior_mgmt_share_pct = 80.0
                  FROM kprl_bonus_period p
                  WHERE p.id = b.period_id AND p.date_end >= %s
                  RETURNING p.name""", (NEW_RULES_FROM,))
    names = [r[0] for r in cr.fetchall()]
    _logger.info('Team bonus 80/20 + 50%% sales-track weighting set for: %s',
                 ', '.join(names) or 'no period')
    env = api.Environment(cr, SUPERUSER_ID, {})
    env.invalidate_all()
    env['kprl.bonus.parameter'].search([])._compute_l5_ops_share()
    for eng in env['kprl.bonus.engine'].search([
            ('state', '!=', 'finalized'), ('period_id.date_end', '>=', NEW_RULES_FROM)]):
        if not eng.period_id or not eng.period_id.parameter_ids:
            continue
        try:
            with cr.savepoint():
                eng.action_compute()
        except Exception as exc:  # e.g. EBITDA not entered yet for the period
            _logger.warning('Bonus Engine for %s not recomputed: %s',
                            eng.period_id.display_name, exc)
