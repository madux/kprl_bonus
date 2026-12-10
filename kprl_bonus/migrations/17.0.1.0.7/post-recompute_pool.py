import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """Recompute pool contributions and refresh live engine runs."""
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    Pool = env['kprl.product.pool']
    pools = Pool.search([])
    env.add_to_compute(Pool._fields['pool_contribution'], pools)
    env.flush_all()
    engines = env['kprl.bonus.engine'].search(
        [('state', '!=', 'finalized'), ('period_id', '!=', False)])
    for engine in engines:
        try:
            engine.action_compute()
            env.flush_all()
        except Exception as exc:
            _logger.warning('Could not recompute engine %s (%s): %s',
                            engine.id, engine.period_id.name, exc)
