"""Sales Engine, national roles (GM / NSM / Head Tech = NTSM), on the ORM.

Guards the fault found on Q3-2026: with the national inputs and the payout
totals in ONE stored compute there was a dependency loop, and a national row
kept an old sales gate (NSM 0.00 while GM 0.24 at the same attainment), so
its sales commission paid 0 and the engine total went stale.

Run: odoo-bin -d DB -u kprl_bonus --test-tags /kprl_bonus --stop-after-init
"""
from odoo.tests.common import TransactionCase, tagged

NAT = ('gm', 'nsm', 'headtech')


@tagged('post_install', '-at_install')
class TestNationalRolesEngine(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.period = env['kprl.bonus.period'].create({
            'name': 'TEST-NAT-2099-Q1', 'date_start': '2099-01-01', 'date_end': '2099-03-31',
            'national_sales_target': 1000000000.0})
        cls.param = env['kprl.bonus.parameter'].create({
            'period_id': cls.period.id, 'retrieval_commission_rate': 0.60})
        cls.terr = env['kprl.territory'].create({'name': 'TEST-REGION', 'target_source': 'team'})
        cls.office = env['kprl.territory'].create({'name': 'TEST-OFFICE', 'is_walkin': True})

        grade = env['kprl.grade'].search([], limit=1)
        seq = iter(range(990001, 990099))

        def emp(name, role, terr=False, **kw):
            vals = {'name': name, 'sales_role': role, 'territory_id': terr and terr.id,
                    'staff_id': 'KPRL/%d' % next(seq), 'grade_id': grade.id,
                    'pool_type': 'SALES' if terr else 'SUP', 'track': 'sales' if terr else 'both'}
            vals.update(kw)
            return env['kprl.employee'].create(vals)

        cls.gm = emp('T GM', 'gm')
        cls.nsm = emp('T NSM', 'nsm')
        cls.ht = emp('T NTSM', 'headtech')
        cls.rsm = emp('T RSM', 'rsm', cls.terr)
        cls.asm1 = emp('T ASM1', 'asm', cls.terr)
        cls.asm2 = emp('T ASM2', 'asm', cls.terr)
        Perf = env['kprl.performance.input']
        cls.perf = {}
        for e, target, sales, retr in ((cls.rsm, 400e6, 250e6, 230e6),
                                       (cls.asm1, 300e6, 180e6, 170e6),
                                       (cls.asm2, 300e6, 130e6, 120e6)):
            cls.perf[e.id] = Perf.create({
                'period_id': cls.period.id, 'employee_id': e.id, 'own_target': target,
                'own_sales': sales, 'own_retrievals': retr, 'prod_know': 0.8, 'call_rep': 0.8,
                'coverage': 0.8, 'new_cust': 0.8, 'sales_years': 3})
        cls.engine = env['kprl.territory.engine'].create({'period_id': cls.period.id})
        cls.engine._sync_rates()
        Line = env['kprl.territory.engine.lines']
        for e in (cls.gm, cls.nsm, cls.ht, cls.rsm, cls.asm1, cls.asm2):
            Line.create({'territory_engine_id': cls.engine.id, 'employee_id': e.id})
        env['kprl.territory.payout'].create({
            'territory_id': cls.office.id, 'period_id': cls.period.id,
            'territory_sales': 20e6, 'territory_retrival': 20e6})

    # ------------------------------------------------------------------
    def _nat(self):
        return self.engine.kprl_employee_engine_line_ids.filtered(
            lambda l: l.role_id.role in NAT)

    def _line(self, emp):
        return self.engine.kprl_employee_engine_line_ids.filtered(
            lambda l: l.employee_id == emp)

    def _check_consistent(self, msg):
        """Every national row: stored attainment / gates / pots equal what the
        spec gives from the stored national figures; totals equal the rows."""
        self.env.flush_all()
        self.env.invalidate_all()
        eng = self.engine
        s_rate = eng.sales_commission_rate / 100.0
        r_rate = eng.retrival_commission_rate / 100.0
        shares = eng._sales_shares()
        self.assertEqual(len(self._nat()), 3, msg)
        for ln in self._nat():
            role = ln.role_id.role
            sales, retr, target = eng._national_figures(role)
            attain = sales / target
            rate = retr / sales
            ramp = lambda v, lo, hi: max(0.0, min(1.0, (v - lo) / (hi - lo)))
            sgate = ramp(attain, ln.sales_floor, ln.min_sales)
            rgate = ramp(rate, ln.retrival_floor, ln.min_retrival)
            pot_s = sales * shares[role] * s_rate
            pot_r = retr * shares[role] * r_rate
            self.assertAlmostEqual(ln.sales_attain, attain, 9, '%s %s attainment' % (msg, role))
            self.assertAlmostEqual(ln.sales_gate, sgate, 9, '%s %s SALES GATE is stale' % (msg, role))
            self.assertAlmostEqual(ln.retrival_gate, rgate, 9, '%s %s retrieval gate' % (msg, role))
            self.assertAlmostEqual(ln.commission_sales, pot_s, 2, '%s %s sales pot' % (msg, role))
            self.assertAlmostEqual(ln.commission_retrival, pot_r, 2, '%s %s collection pot' % (msg, role))
            # spec S8: the two pots are gated separately
            self.assertAlmostEqual(ln.eligible_commission, sgate * pot_s + rgate * pot_r, 2,
                                   '%s %s eligible = M*P + N*Q' % (msg, role))
        lines = eng.kprl_employee_engine_line_ids
        self.assertAlmostEqual(eng.total_sales_payout, sum(lines.mapped('sales_payout')), 2,
                               '%s: engine total = sum of rows' % msg)
        self.assertAlmostEqual(eng.total_eligible_commission,
                               sum(lines.mapped('eligible_commission')), 2, msg)

    # ------------------------------------------------------------------
    def test_01_national_rows_follow_every_input_change(self):
        eng = self.engine
        self.assertAlmostEqual(eng.national_actual_sales, 560e6, 2)
        self.assertAlmostEqual(eng.national_actual_retrivals, 520e6, 2)
        self._check_consistent('initial')
        gates = set(round(g, 9) for g in self._nat().mapped('sales_gate'))
        self.assertEqual(len(gates), 1, 'GM, NSM and Head Tech share one national sales gate')
        # attainment 56% -> (0.56 - 0.50) / 0.25
        self.assertAlmostEqual(gates.pop(), 0.24, 6)

        self.perf[self.asm1.id].write({'own_sales': 260e6})          # national up
        self._check_consistent('after ASM sales change')
        self.perf[self.rsm.id].write({'own_retrievals': 150e6})      # collections down
        self._check_consistent('after RSM retrieval change')
        self.period.write({'national_sales_target': 800e6})          # target changed
        self._check_consistent('after national target change')
        self.perf[self.asm2.id].write({'own_sales': 20e6, 'own_retrievals': 19e6})
        self._check_consistent('after ASM2 drop')

    def test_02_collections_paid_when_sales_gate_is_zero(self):
        """National attainment under 50%: the sales pot pays nothing, the
        collection pot still pays GM / NSM / Head Tech (spec S8, mistake #3)."""
        self.period.write({'national_sales_target': 2000e6})         # 28% attainment
        self._check_consistent('low attainment')
        for ln in self._nat():
            self.assertEqual(ln.sales_gate, 0.0)
            self.assertGreater(ln.commission_retrival, 0.0)
            self.assertAlmostEqual(ln.eligible_commission, ln.commission_retrival, 2)
            self.assertGreater(ln.sales_payout, 0.0, '%s must be paid on collections' % ln.role_id.role)

    def test_03_head_tech_is_paid_on_five_percent(self):
        ln = self._line(self.ht)
        self.assertAlmostEqual(ln.eff_pool_share, 0.05, 6)
        self.assertAlmostEqual(ln.commission_sales, 560e6 * 0.05 * 0.004, 2)
        self.assertAlmostEqual(ln.commission_retrival, 520e6 * 0.05 * 0.006, 2)

    def test_04_walkin_sales_benefit_only_the_roles_the_ceo_ticked(self):
        eng = self.engine
        self.assertAlmostEqual(eng.walkin_sales, 20e6, 2)
        self.assertEqual(eng._walkin_roles(), ())
        before = {l.role_id.role: (l.sales_attain, l.commission_sales, l.commission_retrival)
                  for l in self._nat()}
        self.param.write({'walkin_benefit_gm': True})
        self._check_consistent('GM credited with walk-in')
        gm, nsm, ht = self._line(self.gm), self._line(self.nsm), self._line(self.ht)
        self.assertAlmostEqual(gm.sales_attain, 580e6 / 1000e6, 9)
        self.assertAlmostEqual(gm.commission_sales, 580e6 * 0.09 * 0.004, 2)
        self.assertAlmostEqual(gm.commission_retrival, 540e6 * 0.09 * 0.006, 2)
        for ln in (nsm, ht):
            self.assertAlmostEqual(ln.sales_attain, before[ln.role_id.role][0], 9)
            self.assertAlmostEqual(ln.commission_sales, before[ln.role_id.role][1], 2)
            self.assertAlmostEqual(ln.commission_retrival, before[ln.role_id.role][2], 2)
        # national totals themselves never include walk-in
        self.assertAlmostEqual(eng.national_actual_sales, 560e6, 2)
        self.param.write({'walkin_benefit_gm': False})
        self._check_consistent('walk-in removed again')
        self.assertAlmostEqual(self._line(self.gm).sales_attain, before['gm'][0], 9)

    def test_05_period_without_settings_uses_the_approved_rules(self):
        rules = self.engine._rules()
        self.assertTrue(rules.option_d and rules.separate_legs)
        self.param.unlink()
        self.env.invalidate_all()
        rules = self.engine._rules()
        self.assertTrue(rules.option_d and rules.separate_legs,
                        'no Control Panel must never mean the old v31 formula')
        self.assertAlmostEqual(rules.min_collection, 0.70, 6)

    def test_90_new_period_uses_simulation_c_rates(self):
        """Client decision (Simulation C): 0.4% of sales, 0.3% of collections."""
        period = self.env['kprl.bonus.period'].create({
            'name': 'TEST-SIMC-2098-Q1', 'date_start': '2098-01-01', 'date_end': '2098-03-31'})
        param = self.env['kprl.bonus.parameter'].create({'period_id': period.id})
        self.assertAlmostEqual(param.sales_commission_rate, 0.40, 6)
        self.assertAlmostEqual(param.retrieval_commission_rate, 0.30, 6)
        engine = self.env['kprl.territory.engine'].create({'period_id': period.id})
        engine._sync_rates()
        self.assertAlmostEqual(engine.retrival_commission_rate, 0.30, 6)

    def test_91_new_period_uses_team_bonus_rules(self):
        """CEO/MD 28 Dec 2026: 80/20, sales track at 50%, no sales-track minimum."""
        from odoo.addons.kprl_bonus.models.compensation.policy import PolicySnapshot
        from odoo.exceptions import ValidationError
        period = self.env['kprl.bonus.period'].create({
            'name': 'TEST-TB-2098-Q2', 'date_start': '2098-04-01', 'date_end': '2098-06-30'})
        param = self.env['kprl.bonus.parameter'].create({'period_id': period.id})
        self.assertAlmostEqual(param.senior_mgmt_share_pct, 80.0, 6)
        self.assertAlmostEqual(param.l5_ops_support_share_pct, 20.0, 6)
        self.assertAlmostEqual(param.sales_track_weight_pct, 50.0, 6)
        self.assertFalse(param.floor_for_sales_track)
        snap = PolicySnapshot.from_mapping(param)
        self.assertAlmostEqual(snap.senior_mgmt_share_of_sup, 0.80, 9)
        self.assertAlmostEqual(snap.sales_track_weight, 0.50, 9)
        self.assertFalse(snap.floor_for_sales_track)
        param.sales_track_weight_pct = 0.0
        self.assertEqual(PolicySnapshot.from_mapping(param).sales_track_weight, 0.0)
        with self.assertRaises(ValidationError):
            param.sales_track_weight_pct = 120.0
