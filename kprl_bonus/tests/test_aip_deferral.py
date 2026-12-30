"""Annual Management Incentive on the ORM: where every number comes from, the
five rules, the deferral from the Control Panel, and Behaviour 0 (Odoo tests).

Run: odoo-bin -d DB -u kprl_bonus --test-tags /kprl_bonus --stop-after-init
"""
from types import SimpleNamespace

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests.common import TransactionCase, new_test_user, tagged

QUARTERS = (('Q1', '2097-01-01', '2097-03-31'), ('Q2', '2097-04-01', '2097-06-30'),
            ('Q3', '2097-07-01', '2097-09-30'), ('Q4', '2097-10-01', '2097-12-31'))
APPRAISALS = (80.0, 90.0, 0.0, 100.0)      # Q3 has no score: left out -> average 90%


@tagged('post_install', '-at_install')
class TestAip(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.periods, cls.params = [], []
        for label, start, end in QUARTERS:
            period = env['kprl.bonus.period'].create({
                'name': 'TEST-2097-%s' % label, 'date_start': start, 'date_end': end,
                'revenue_amount': 1000.0, 'ebitda_amount': 400.0, 'state': 'active'})
            cls.periods.append(period)
            cls.params.append(env['kprl.bonus.parameter'].create({'period_id': period.id}))
        cls.param = cls.params[3]
        grade = env['kprl.grade'].search([('aip_eligible', '=', True)], order='yp_points desc', limit=1)
        cls.grade = grade
        cls.emp = env['kprl.employee'].create({
            'name': 'T AIP', 'staff_id': 'KPRL/990801', 'grade_id': grade.id,
            'pool_type': 'SUP', 'track': 'ops', 'skill_premium_pts': 2.0})
        for period, score in zip(cls.periods, APPRAISALS):
            env['kprl.performance.input'].create({
                'period_id': period.id, 'employee_id': cls.emp.id, 'appraisal_score': score})
        cls.annual = env['kprl.annual.input'].create({
            'year': '2097', 'annual_revenue_target': 1000000000.0})
        cls.pool = env['kprl.aip.pool'].create({'name': '2097', 'year': '2097'})

    # ------------------------------------------------------------------
    def _complete(self):
        for period in self.periods:
            if period.state != 'closed':
                period.action_close()
        self.annual.action_approve_budget()
        self.annual.write({'board_score': 0.80, 'board_minute_ref': 'BM/2097/12'})

    def _line(self):
        return self.pool.line_ids.filtered(lambda l: l.employee_id == self.emp)

    def _ledger(self):
        return self.env['kprl.deferred.ledger'].search([
            ('employee_id', '=', self.emp.id), ('aip_pool_id', '=', self.pool.id)])

    # ------------------------------------------------------------------
    def test_01_incomplete_until_every_input_is_in(self):
        """Rule 2: locked quarters only; an incomplete AIP calculates nothing."""
        self.pool.action_compute()
        self.assertEqual(self.pool.state, 'incomplete')
        self.assertFalse(self.pool.line_ids)
        self.assertEqual(self.pool.effective_pool, 0.0)
        for text in ('Q1 is not locked', 'Q4 is not locked', 'budget approval', 'Board'):
            self.assertIn(text, self.pool.completeness)
        for period in self.periods[:3]:
            period.action_close()
        self.annual.action_approve_budget()
        self.annual.write({'board_score': 0.80, 'board_minute_ref': 'BM/2097/12'})
        self.pool.action_compute()
        self.assertEqual(self.pool.state, 'incomplete', 'Q4 still open')
        self.assertIn('Q4 is not locked', self.pool.completeness)
        self.assertNotIn('Q1 is not locked', self.pool.completeness)
        self.periods[3].action_close()
        self.pool.action_compute()
        self.assertEqual(self.pool.state, 'provisional')
        self.assertFalse(self.pool.completeness)

    def test_02_closing_a_quarter_stores_the_score(self):
        period, param = self.periods[0], self.params[0]
        self.assertFalse(period.locked_on)
        period.action_close()
        self.assertAlmostEqual(period.locked_company_score, param.company_scorecard_total, 9)
        self.assertAlmostEqual(period.locked_ebitda_margin, 40.0, 6)
        self.assertTrue(period.locked_on)
        self.assertEqual(period.locked_by, self.env.user)
        self.assertEqual(period.quarter_number(), 1)
        self.assertEqual(period.aip_year(), 2097)
        period.action_draft()
        self.assertFalse(period.locked_on)

    def test_03_every_number_comes_from_its_owner(self):
        self._complete()
        self.pool.action_compute()
        pool = self.pool
        self.assertAlmostEqual(pool.annual_revenue_target, 1000000000.0, 2)
        self.assertAlmostEqual(pool.gross_pool, 2000000.0, 2)             # 0.2%
        self.assertAlmostEqual(pool.full_year_ebitda, 40.0, 6)            # average of 4 quarters
        self.assertEqual(pool.gate_factor, 1.0)
        scores = [p.locked_company_score for p in self.periods]
        self.assertAlmostEqual(pool.avg_kpi, sum(scores) / 4.0, 6)
        self.assertAlmostEqual(pool.composite, 0.6 * pool.avg_kpi + 0.4 * 0.80, 6)
        self.assertAlmostEqual(pool.effective_pool, pool.funded_pool * pool.aip_mult, 2)
        ln = self._line()
        self.assertAlmostEqual(ln.aip_points, self.grade.yp_points + 2.0, 6)     # grade + skill
        self.assertAlmostEqual(ln.annual_appraisal, 0.90, 6)                     # (80+90+100)/3
        self.assertAlmostEqual(ln.appraisal_multiplier, 0.90, 6)
        self.assertAlmostEqual(ln.weighted_score, ln.aip_points * 0.90, 6)
        self.assertIn('-', ln.quarter_appraisals)
        # rule 4: total paid equals the effective pool
        n = len(pool.line_ids)
        self.assertAlmostEqual(sum(pool.line_ids.mapped('amount')), pool.effective_pool, delta=0.005 * n + 0.01)
        self.assertAlmostEqual(pool.total_allocated, pool.effective_pool, delta=0.005 * n + 0.01)

    def test_04_profit_gate_is_all_or_nothing(self):
        self._complete()
        self.periods[0].action_draft()
        self.periods[0].write({'ebitda_amount': 0.0, 'state': 'active'})       # 0, 40, 40, 40 -> 30%
        self.periods[0].action_close()
        self.pool.action_compute()
        self.assertAlmostEqual(self.pool.full_year_ebitda, 30.0, 6)
        self.assertEqual(self.pool.gate_factor, 1.0)
        self.periods[1].action_draft()
        self.periods[1].write({'ebitda_amount': 399.0, 'state': 'active'})     # average 29.975%
        self.periods[1].action_close()
        self.pool.action_compute()
        self.assertEqual(self.pool.state, 'provisional')
        self.assertEqual(self.pool.gate_factor, 0.0)
        self.assertEqual(self.pool.effective_pool, 0.0)
        self.assertEqual(sum(self.pool.line_ids.mapped('amount')), 0.0)

    def test_05_provisional_until_the_ceo_approves(self):
        self._complete()
        self.pool.action_compute()
        with self.assertRaises(UserError):
            self.pool.action_post_deferred()
        finance = new_test_user(self.env, login='t_aip_fin', groups='kprl_bonus.group_kprl_finance')
        with self.assertRaises(AccessError):
            self.pool.with_user(finance).action_approve()
        ceo = new_test_user(self.env, login='t_aip_ceo', groups='kprl_bonus.group_kprl_ceo')
        self.pool.with_user(ceo).action_approve()
        self.assertEqual(self.pool.state, 'approved')
        self.assertEqual(self.pool.approved_by, ceo)
        with self.assertRaises(UserError):
            self.pool.action_compute()                 # approved figures cannot be recomputed
        self.pool.action_post_deferred()
        self.assertEqual(self.pool.state, 'paid')

    def test_06_annual_input_limits_and_owners(self):
        with self.assertRaises(ValidationError):
            self.annual.aip_pool_rate = 0.003          # 0.2% is the maximum
        with self.assertRaises(ValidationError):
            self.annual.aip_gate_threshold = 29.9      # never below 30
        with self.assertRaises(ValidationError):
            self.annual.board_score = 1.2
        self.annual.aip_pool_rate = 0.001              # the CEO may lower it
        finance = new_test_user(self.env, login='t_aip_fin2', groups='kprl_bonus.group_kprl_finance')
        with self.assertRaises(AccessError):
            self.annual.with_user(finance).write({'board_score': 0.9, 'board_minute_ref': 'x'})
        self.annual.with_user(finance).write({'annual_revenue_target': 2000000000.0})
        self.annual.with_user(finance).action_approve_budget()
        with self.assertRaises(AccessError):
            self.annual.with_user(finance).write({'annual_revenue_target': 1.0})   # locked
        self.assertTrue(self.annual.message_ids, 'changes are recorded with who and when')

    def test_07_deferral_from_the_control_panel(self):
        self.assertAlmostEqual(self.param.aip_deferred_rate_param, 20.0, 6)   # workbook B43
        self._complete()
        self.pool.action_compute()
        self.assertAlmostEqual(self.pool.deferral_rate, 0.20, 9)
        self.assertEqual(self.pool.deferral_source, 'Control Panel TEST-2097-Q4')
        ln = self._line()
        self.assertGreater(ln.amount, 0.0)
        self.assertAlmostEqual(ln.deferred_amount, ln.amount * 0.20, delta=0.02)
        self.assertAlmostEqual(ln.deferred_amount + ln.immediate_amount, ln.amount, 2)
        self.pool.state = 'approved'
        self.pool.action_post_deferred()
        self.assertEqual(len(self._ledger()), 1)
        self.assertEqual(self._ledger().source, 'aip')
        # the client's setting: nothing deferred
        self.param.aip_deferred_rate_param = 0.0
        self.pool.state = 'provisional'
        self.pool.action_compute()
        self.assertEqual(self.pool.deferral_rate, 0.0)
        for line in self.pool.line_ids:
            self.assertEqual(line.deferred_amount, 0.0)
            self.assertAlmostEqual(line.immediate_amount, line.amount, 2)
        self.pool.state = 'approved'
        self.pool.action_post_deferred()
        self.assertFalse(self._ledger(), 'open AIP ledger entry must be removed at 0%')

    def test_08_duplicate_closed_quarter_blocks_the_aip(self):
        self._complete()
        extra = self.env['kprl.bonus.period'].create({
            'name': 'TEST-2097-Q2-B', 'date_start': '2097-04-01', 'date_end': '2097-06-30',
            'state': 'active'})
        self.env['kprl.bonus.parameter'].create({'period_id': extra.id})
        extra.action_close()
        self.pool.action_compute()
        self.assertEqual(self.pool.state, 'incomplete')
        self.assertIn('Q2 has more than one Closed period', self.pool.completeness)

    def test_09_behaviour_zero_is_a_score_not_missing(self):
        sim = self.env['kprl.payout.simulator']
        self.assertIsNone(sim._behaviour_25(None))
        self.assertIsNone(sim._behaviour_25(self.env['kprl.performance.input']))
        zero = SimpleNamespace(team_pct=0.0, potential_assessment_score=0.0, current_assessment_score=0.0)
        self.assertEqual(sim._behaviour_25(zero), 0.0)
        self.assertAlmostEqual(sim._behaviour_25(SimpleNamespace(team_pct=8.44)), 8.44, 6)
        pms = SimpleNamespace(team_pct=0.0, potential_assessment_score=60.0, current_assessment_score=40.0)
        self.assertAlmostEqual(sim._behaviour_25(pms), 12.5, 6)
