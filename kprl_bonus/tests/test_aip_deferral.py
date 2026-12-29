"""AIP deferral comes from the Control Panel; Behaviour 0 is a score (Odoo tests).

Run: odoo-bin -d DB -u kprl_bonus --test-tags /kprl_bonus --stop-after-init
"""
from types import SimpleNamespace

from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestAipDeferral(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.early = env['kprl.bonus.period'].create({
            'name': 'TEST-AIP-2097-Q1', 'date_start': '2097-01-01', 'date_end': '2097-03-31'})
        cls.late = env['kprl.bonus.period'].create({
            'name': 'TEST-AIP-2097-Q4', 'date_start': '2097-10-01', 'date_end': '2097-12-31'})
        env['kprl.bonus.parameter'].create({'period_id': cls.early.id, 'aip_deferred_rate_param': 35.0})
        cls.param = env['kprl.bonus.parameter'].create({'period_id': cls.late.id})
        grade = env['kprl.grade'].search([('aip_eligible', '=', True)], limit=1)
        cls.emp = env['kprl.employee'].create({
            'name': 'T AIP', 'staff_id': 'KPRL/990801', 'grade_id': grade.id,
            'pool_type': 'SUP', 'track': 'ops'})
        env['kprl.performance.input'].create({
            'period_id': cls.late.id, 'employee_id': cls.emp.id, 'appraisal_score': 90.0})
        cls.pool = env['kprl.aip.pool'].create({
            'name': '2097', 'year': '2097', 'annual_revenue_target': 1000000000.0,
            'full_year_ebitda': 40.0, 'q1_kpi': 0.9, 'q2_kpi': 0.9, 'q3_kpi': 0.9, 'q4_kpi': 0.9})

    def _line(self):
        return self.pool.line_ids.filtered(lambda l: l.employee_id == self.emp)

    def _ledger(self):
        return self.env['kprl.deferred.ledger'].search([
            ('employee_id', '=', self.emp.id), ('aip_pool_id', '=', self.pool.id)])

    def test_01_new_control_panel_defaults_to_workbook_rate(self):
        self.assertAlmostEqual(self.param.aip_deferred_rate_param, 20.0, 6)

    def test_02_rate_comes_from_latest_period_of_the_year(self):
        self.pool.action_compute()
        self.assertAlmostEqual(self.pool.deferral_rate, 0.20, 9)        # Q4, not Q1's 35%
        self.assertEqual(self.pool.deferral_source, 'Control Panel TEST-AIP-2097-Q4')
        ln = self._line()
        self.assertGreater(ln.amount, 0.0)
        self.assertAlmostEqual(ln.deferred_amount, ln.amount * 0.20, delta=0.02)
        self.assertAlmostEqual(ln.immediate_amount, ln.amount * 0.80, delta=0.02)

    def test_03_zero_rate_defers_nothing_and_clears_the_ledger(self):
        self.pool.action_compute()
        self.pool.action_post_deferred()
        self.assertEqual(len(self._ledger()), 1)
        self.assertEqual(self._ledger().source, 'aip')
        self.param.aip_deferred_rate_param = 0.0
        self.pool.action_compute()
        self.assertEqual(self.pool.deferral_rate, 0.0)
        for ln in self.pool.line_ids:
            self.assertEqual(ln.deferred_amount, 0.0)
            self.assertAlmostEqual(ln.immediate_amount, ln.amount, delta=0.02)
        self.pool.action_post_deferred()
        self.assertFalse(self._ledger(), 'open AIP ledger entry must be removed at 0%')

    def test_04_year_without_control_panel_keeps_the_pool_rate(self):
        pool = self.env['kprl.aip.pool'].create({
            'name': '2096', 'year': '2096', 'annual_revenue_target': 1000000000.0,
            'full_year_ebitda': 40.0, 'q1_kpi': 0.9, 'deferral_rate': 0.25})
        pool.action_compute()
        self.assertAlmostEqual(pool.deferral_rate, 0.25, 9)
        self.assertIn('No Control Panel', pool.deferral_source)

    def test_05_behaviour_zero_is_a_score_not_missing(self):
        sim = self.env['kprl.payout.simulator']
        self.assertIsNone(sim._behaviour_25(None))
        self.assertIsNone(sim._behaviour_25(self.env['kprl.performance.input']))
        zero = SimpleNamespace(team_pct=0.0, potential_assessment_score=0.0, current_assessment_score=0.0)
        self.assertEqual(sim._behaviour_25(zero), 0.0)
        self.assertAlmostEqual(sim._behaviour_25(SimpleNamespace(team_pct=8.44)), 8.44, 6)
        pms = SimpleNamespace(team_pct=0.0, potential_assessment_score=60.0, current_assessment_score=40.0)
        self.assertAlmostEqual(sim._behaviour_25(pms), 12.5, 6)
