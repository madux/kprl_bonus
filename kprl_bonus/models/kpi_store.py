# -*- coding: utf-8 -*-
import logging
import json
import requests
from datetime import datetime

from odoo import models, fields, api
from odoo.exceptions import UserError, ValidationError
from requests.exceptions import RequestException

_logger = logging.getLogger(__name__)


class KpiStore(models.Model):
    _name = 'kprl.kpi.store'
    _description = 'KPI Store - Appraisal API Fetcher'
    _rec_name = 'display_name'

    api_url = fields.Char(
        string='Appraisal API URL',
        required=True,
        default='https://kachelan.odoo.com/api/pms/appraisal',
    )
    token = fields.Char(
        string='API Token',
        required=True,
        default='MY_STATIC_SECRET_TOKEN_123456',
    )
    staff_id = fields.Char(
        string='Staff ID',
        help='The employee_number to pass to the API (maps to kprl.employee.staff_id)',
    )
    date_from = fields.Date(string='Date From (Optional)')
    period_id = fields.Many2one(
        'kprl.bonus.period', string='Target Period',
        help='Period to push appraisal scores into kprl.performance.input',
    )
    state = fields.Selection(
        [('draft', 'Draft'), ('completed', 'Completed')],
        string='Status', default='draft',
    )
    kpi_store_line_ids = fields.One2many(
        'kprl.kpi.store.line', 'kpi_store_id', string='KPI Store Lines',
    )
    raw_result = fields.Text(string='Raw API Result')
    raw_attachment_id = fields.Many2one(
        'ir.attachment', string='Full PMS Response', readonly=True, copy=False,
        help='Complete JSON returned by PMS on the last fetch (Raw API Result is cut at 5,000 characters).')
    pms_overview = fields.Text(string='PMS Overview', readonly=True, copy=False)
    result_message = fields.Char(string='Result Message')
    employee_id = fields.Many2one(
        'kprl.employee', string='Matched Employee',
        compute='_compute_employee_id', store=True,
    )

    @api.depends('staff_id')
    def _compute_employee_id(self):
        for rec in self:
            if rec.staff_id:
                emp = self._find_kprl_employee(rec.staff_id)
                rec.employee_id = emp.id if emp else False
            else:
                rec.employee_id = False

    @api.model
    def _call_appraisal_api(self, api_url, token, employee_number=False, date_from=False):
        """POST to the appraisal API.

        Envelope: result.result.success + result.result.data[] with keys
        employee_number / employee_name / work_email / department_name /
        phone / average_aggregate / overall_score / potential_assessment_score /
        current_assessment_score / employment_date (YYYY-MM-DD or null).
        Returns (result_dict, raw_text). Console-logs status, top-level
        keys, record count and a first-record sample for inspection."""
        URL = api_url or "https://kachelan.odoo.com/api/pms/appraisal"
        TOKEN = token or "MY_STATIC_SECRET_TOKEN_123456"
        headers = {
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": "application/json",
        }
        payload = {
            "employee_number": employee_number or False,
            "date_from": date_from or None,
        }
        _logger.info("KPRL KPI Store: POST %s payload=%s", URL, payload)
        try:
            response = requests.post(
                URL,
                headers=headers,
                json=payload,
                timeout=30,
                verify=False,
            )
        except RequestException as e:
            _logger.exception("KPRL KPI Store: connection failed for %s", URL)
            raise ValidationError(f"Unable to reach Appraisal API.\n{str(e)}")
        if response.status_code >= 400:
            _logger.warning(
                "KPRL KPI Store: HTTP %s body=%s",
                response.status_code, (response.text or "")[:2000],
            )
            raise ValidationError(
                f"Appraisal API returned HTTP {response.status_code}.\n{(response.text or '')[:500]}"
            )
        try:
            result = response.json()
        except ValueError:
            _logger.warning("KPRL KPI Store: non-JSON body=%s", (response.text or "")[:2000])
            raise ValidationError("Appraisal API did not return JSON.")
        keys = list(result.keys()) if isinstance(result, dict) else type(result).__name__
        _logger.info("KPRL KPI Store: HTTP %s top-level keys=%s", response.status_code, keys)
        inner = (result.get("result", {}) or {}) if isinstance(result, dict) else {}
        data = inner.get("data", [])
        sample = data[0] if isinstance(data, list) and data else None
        _logger.info(
            "KPRL KPI Store: %s record(s); sample=%s",
            len(data) if isinstance(data, list) else "?",
            json.dumps(sample, default=str)[:2000],
        )
        return result, (response.text or "")

    def action_fetch_kpi(self):
        self.ensure_one()
        date_from = self.date_from.strftime("%Y-%m-%d") if self.date_from else None
        result, _raw = self._call_appraisal_api(
            self.api_url, self.token, self.staff_id or False, date_from,
        )
        return result

    @api.model
    def _numbers_equal(self, a, b):
        """Separator-tolerant staff-ID match: Odoo uses dashes (KPRL-043),
        PMS uses slashes (KPRL/043). Case/whitespace-insensitive."""
        if not a or not b:
            return False
        norm = lambda n: str(n).strip().upper().replace("-", "/")
        return norm(a) == norm(b)

    @api.model
    def _numbering_sample(self, data, limit=20):
        """Employee_numbers seen in a PMS data list (for logs + messages)."""
        return [r.get("employee_number") for r in (data or [])
                if isinstance(r, dict) and r.get("employee_number")][:limit]

    @api.model
    def _numbering_hint(self, sample, total=None, limit=10):
        """Human-readable PMS numbering sample for error messages shown
        to users (who cannot open odoo.log)."""
        nums = [str(n) for n in (sample or []) if n]
        if not nums:
            return "PMS returned no employee records at all."
        shown = ", ".join(nums[:limit])
        n_total = total if total is not None else len(nums)
        extra = "" if n_total <= limit else " (+%d more)" % (n_total - limit)
        return "PMS uses IDs like: %s%s." % (shown, extra)

    @api.model
    def _fetch_with_fallback(self, api_url, token, employee_number=False, date_from=False):
        """Targeted fetch, falling back to an unfiltered pull matched locally.

        The PMS sometimes answers a targeted lookup with 'Employee not
        found' even though the employee exists (numbering/format drift).
        In that case we pull unfiltered, log the numbering the PMS
        actually uses, and match locally. Returns (result, raw_text,
        data_list, numbering_sample) of the effective call, where
        numbering_sample is the list of PMS employee_numbers seen (used
        to show the user the real PMS numbering in error messages)."""
        result, raw_text = self._call_appraisal_api(
            api_url, token, employee_number or False, date_from,
        )
        inner = (result.get("result", {}) or {}) if isinstance(result, dict) else {}
        if isinstance(inner, dict) and inner.get("error"):
            raise ValidationError(
                f"Appraisal API error.\n{str(inner.get('error'))[:500]}"
            )
        data = (inner.get("data", []) or []) if isinstance(inner, dict) else []
        if data or not employee_number:
            return result, raw_text, data, self._numbering_sample(data)
        _logger.info(
            "KPRL KPI Store: no hit for '%s' (%s); retrying unfiltered pull",
            employee_number, inner.get("message") or "no message",
        )
        result2, raw2 = self._call_appraisal_api(api_url, token, False, date_from)
        inner2 = (result2.get("result", {}) or {}) if isinstance(result2, dict) else {}
        data2 = (inner2.get("data", []) or []) if isinstance(inner2, dict) else []
        nums = [r.get("employee_number") for r in data2 if isinstance(r, dict)][:20]
        _logger.info(
            "KPRL KPI Store: unfiltered pull returned %d record(s); "
            "PMS numbering sample=%s",
            len(data2), nums,
        )
        matched = [
            r for r in data2
            if isinstance(r, dict) and self._numbers_equal(r.get("employee_number"), employee_number)
        ]
        if matched:
            _logger.info(
                "KPRL KPI Store: '%s' matched in unfiltered pull as '%s'",
                employee_number,
                matched[0].get("employee_number") if isinstance(matched[0], dict) else "?",
            )
            return result2, raw2, matched, self._numbering_sample(data2)
        return result2, raw2, [], self._numbering_sample(data2)

    @api.model
    def _behaviour_scores_from_pms(self, rec):
        """Per-employee behavioural scores from one PMS record dict.

        Reads potential_assessment_score + current_assessment_score
        (missing/null -> 0.0), averages them, and normalises the total
        into the Behaviour /25 scale (percent-style values > 25 are
        converted via /100*25, values already 0-25 pass through).
        Returns (potential, current, behaviour_25). Unique per employee:
        call inside the per-record loop, never aggregated across staff.
        """
        rec = rec or {}
        try:
            potential = float(rec.get('potential_assessment_score') or 0.0)
        except (TypeError, ValueError):
            potential = 0.0
        try:
            current = float(rec.get('current_assessment_score') or 0.0)
        except (TypeError, ValueError):
            current = 0.0
        total = (potential + current) / 2.0
        behaviour_25 = total / 100.0 * 25.0 if total > 25.0 else total
        return potential, current, behaviour_25

    def get_department(self, name):
        department = self.env['hr.department'].sudo().search([('name', '=ilike', name)], limit =1)
        if not department:
            department = self.env['hr.department'].sudo().create({
                'name': name
            })
        kprl_department = self.env['kprl.department'].sudo().search([('name', '=ilike', name)], limit =1)
        if not kprl_department:
            kprl_department = self.env['kprl.department'].sudo().create({
                'name': name
            })
        return department.id, kprl_department.id

    @api.model
    @api.model
    def _staff_domain(self, number):
        """OR-domain covering dash/slash drift (KPRL-043 / KPRL/043)."""
        from .kprl_math import staff_id_variants
        variants = staff_id_variants(number)
        if not variants:
            return [('id', '=', 0)]
        dom = [('staff_id', '=', variants[0])]
        for variant in variants[1:]:
            dom = ['|'] + dom + [('staff_id', '=', variant)]
        return dom

    @api.model
    def _find_kprl_employee(self, number):
        if not number:
            return self.env['kprl.employee'].browse()
        return self.env['kprl.employee'].search(self._staff_domain(number), limit=1)

    @api.model
    def _resolve_grade(self, code, name):
        """Match a PMS grade to kprl.grade by the workbook Grade / Level name
        (case, dash and spacing insensitive). `code` is only an alias for the
        name some PMS payloads send. Returns record or False."""
        from .compensation.grade_policy import norm_grade_name
        wanted = [norm_grade_name(x) for x in (name, code) if x and str(x).strip()]
        if not wanted:
            return False
        for grade in self.env['kprl.grade'].search([]):
            if norm_grade_name(grade.name) in wanted:
                return grade
        return False

    @api.model
    def _resolve_manager(self, mgr_number, employee_id=False):
        """Resolve staff_Id to a kprl.employee (tolerant match).
        Returns record or False (missing, blank, or self-reference)."""
        if not mgr_number:
            return False
        mgr = self._find_kprl_employee(mgr_number)
        if not mgr:
            return False
        if employee_id and mgr.id == employee_id:
            return False
        return mgr

    _QUARTER_WORDS = {1: 'FIRST', 2: 'SECOND', 3: 'THIRD', 4: 'FOURTH'}

    @api.model
    def _period_quarter(self, period):
        import re
        m = re.search(r'Q([1-4])', (period.name or '').upper())
        if m:
            return int(m.group(1))
        return ((period.date_start.month - 1) // 3 + 1) if period.date_start else 0

    @api.model
    def _record_period_match(self, rec, period):
        """True / False when the PMS record is dated (or labelled) for this
        period or another one; None when it carries no period information."""
        def _d(v):
            try:
                return fields.Date.to_date(v) if v else None
            except Exception:
                return None
        df, dt = _d(rec.get('date_from')), _d(rec.get('date_to'))
        if df and dt and period.date_start and period.date_end:
            return df <= period.date_end and dt >= period.date_start
        label = str(rec.get('appraisal_year') or '').upper()
        if label:
            q = self._period_quarter(period)
            word = self._QUARTER_WORDS.get(q)
            if word and word in label:
                return True
            if any(w in label for w in self._QUARTER_WORDS.values()) or 'QUARTER' in label:
                return False
        return None

    @api.model
    def _pick_period_record(self, recs, period):
        """The PMS record that belongs to the period, or None. Records of other
        quarters are never used; an undated record is only used when it has a score."""
        if not period:
            return recs[-1] if recs else None
        matched = [r for r in recs if self._record_period_match(r, period) is True]
        if matched:
            return max(matched, key=lambda r: float(r.get('average_aggregate') or 0.0))
        undated = [r for r in recs if self._record_period_match(r, period) is None
                   and float(r.get('average_aggregate') or 0.0) > 0]
        return undated[-1] if undated else None

    @api.model
    def _profile_record(self, recs):
        """The record richest in master data (department, grade, manager...)."""
        keys = ('department_name', 'job_title', 'grade_code', 'grade_name',
                'manager_staff_number', 'employment_date', 'work_email')
        return max(recs, key=lambda r: sum(1 for k in keys if r.get(k)))

    def _store_raw_response(self, raw_text):
        """Keep the complete PMS JSON as an attachment (pretty printed when valid)."""
        self.ensure_one()
        text = raw_text or ''
        try:
            text = json.dumps(json.loads(text), indent=2, ensure_ascii=False)
        except (TypeError, ValueError):
            pass
        old = self.raw_attachment_id
        self.raw_attachment_id = self.env['ir.attachment'].create({
            'name': 'PMS-raw-%s.json' % datetime.now().strftime('%Y%m%d-%H%M%S'),
            'raw': text.encode('utf-8'),
            'mimetype': 'application/json',
            'res_model': self._name,
            'res_id': self.id,
        })
        if old:
            old.unlink()

    def action_download_raw(self):
        self.ensure_one()
        if not self.raw_attachment_id:
            raise UserError('Nothing to download yet. Fetch KPI values first.')
        return {'type': 'ir.actions.act_url',
                'url': '/web/content/%d?download=true' % self.raw_attachment_id.id,
                'target': 'self'}

    @api.model
    def _pms_overview_text(self, data, period):
        """Plain-text summary of what PMS returned, by quarter label."""
        recs = [r for r in (data or []) if isinstance(r, dict)]
        from .kprl_math import normalize_staff_id
        per_staff = {}
        labels = {}
        for r in recs:
            per_staff.setdefault(normalize_staff_id(r.get('employee_number')), []).append(r)
            lab = str(r.get('appraisal_year') or 'no quarter label').upper()
            d = labels.setdefault(lab, {'n': 0, 'scored': 0, 'from': None, 'to': None})
            d['n'] += 1
            d['scored'] += 1 if float(r.get('average_aggregate') or 0.0) > 0 else 0
            for key, fld, fn in (('from', 'date_from', min), ('to', 'date_to', max)):
                v = r.get(fld)
                if v:
                    d[key] = v if d[key] is None else fn(d[key], v)
        lines = ['Records: %d | distinct staff: %d | staff with more than one record: %d' % (
            len(recs), len(per_staff), sum(1 for v in per_staff.values() if len(v) > 1))]
        for lab, d in sorted(labels.items()):
            lines.append('  %s: %d records, %d with a score above 0, dates %s to %s' % (
                lab, d['n'], d['scored'], d['from'] or '-', d['to'] or '-'))
        lines.append('With grade: %d | with department: %d | with manager: %d' % (
            sum(1 for r in recs if r.get('grade_code') or r.get('grade_name')),
            sum(1 for r in recs if r.get('department_name')),
            sum(1 for r in recs if r.get('manager_staff_number'))))
        if period:
            matched = sum(1 for v in per_staff.values()
                          if self._pick_period_record(v, period) is not None)
            lines.append('Target period %s: %d staff have a PMS record for it, %d do not' % (
                period.display_name, matched, len(per_staff) - matched))
        else:
            lines.append('No Target Period set.')
        return chr(10).join(lines)

    @api.model
    def _grade_from_pms_record(self, rec):
        """Grade from one PMS record: grade code/name (and common aliases), then a
        job title that equals a grade name. Returns a record or False; never raises."""
        rec = rec or {}
        code = rec.get('grade_code') or rec.get('grade') or rec.get('grade_level')
        name = rec.get('grade_name')
        grade = self._resolve_grade(code, name)
        if not grade and rec.get('job_title'):
            grade = self._resolve_grade(None, rec.get('job_title'))
        return grade

    def _ensure_manager(self, number, employee_id=False, batch=None, cache=None):
        """Resolve a manager's kprl.employee, creating a minimal one when missing.

        Order: existing employee -> the same PMS batch -> a single PMS lookup ->
        the HR employee with that staff ID -> a bare record with the staff ID as
        its name. Returns the record or False (blank / self reference / failure)."""
        from .kprl_math import normalize_staff_id
        mgr = self._resolve_manager(number, employee_id)
        if mgr:
            return mgr
        sid = normalize_staff_id(number)
        if not sid:
            return False
        if cache is not None and sid in cache:
            return cache[sid]
        Employee = self.env['kprl.employee']
        result = False
        rec = next((r for r in (batch or []) if isinstance(r, dict)
                    and self._numbers_equal(r.get('employee_number'), sid)), None)
        try:
            if rec is None:
                cfg = self if (self and self[:1].api_url) else self.search(
                    [], order='create_date desc, id desc', limit=1)
                if cfg and cfg.api_url and cfg.token:
                    _r, _raw, data, _n = cfg._fetch_with_fallback(
                        cfg.api_url, cfg.token, sid, False)
                    rec = next((r for r in (data or []) if isinstance(r, dict)
                                and self._numbers_equal(r.get('employee_number'), sid)), None)
        except Exception as exc:
            _logger.info("KPRL KPI Store: manager %s not available from PMS: %s", sid, exc)
        if rec is not None:
            try:
                with self.env.cr.savepoint():
                    result = self._sync_employee_record(rec, False, link_manager=False)
            except Exception as exc:
                _logger.info("KPRL KPI Store: full sync of manager %s failed (%s); "
                             "creating a minimal record instead", sid, exc)
                result = False
        if not result:
            # Minimal record. Status "draft" so the grade/pool-type rules for
            # active staff do not apply; set the grade later to activate.
            try:
                with self.env.cr.savepoint():
                    hr = self.env['hr.employee'].search(self._staff_domain(sid), limit=1)
                    name = (rec or {}).get('employee_name') or hr.name or sid
                    if not hr:
                        hr = self.env['hr.employee'].create({'name': name, 'staff_id': sid})
                    result = Employee.create({'name': name, 'employee_id': hr.id,
                                              'staff_id': sid, 'status': 'draft'})
            except Exception as exc:
                _logger.warning("KPRL KPI Store: could not create manager %r: %s", number, exc)
                result = False
        if result:
            _logger.info("KPRL KPI Store: created missing manager %s", sid)
        if cache is not None:
            cache[sid] = result
        return result if (result and result.id != employee_id) else False

    @api.model
    def _validate_batch_records(self, data):
        """Pre-pass: every PMS record's grade + manager must resolve before
        any write happens. Returns a list of human-readable problems."""
        from .kprl_math import normalize_staff_id
        problems = []
        recs = [r for r in (data or []) if isinstance(r, dict) and r.get('employee_number')]
        incoming = {normalize_staff_id(r.get('employee_number')) for r in recs}
        existing = {normalize_staff_id(s) for s in
                    self.env['kprl.employee'].search([]).mapped('staff_id')}
        known = {s for s in (incoming | existing) if s}
        for rec in recs:
            sid = rec.get('employee_number')
            if rec.get('grade_code') or rec.get('grade_name'):
                if not self._resolve_grade(rec.get('grade_code'), rec.get('grade_name')):
                    problems.append(
                        "%s: grade code=%r name=%r not found in Odoo grades. "
                        "Update PMS grade_name/grade_code." % (
                            sid, rec.get('grade_code'), rec.get('grade_name')))
            mgr = rec.get('manager_staff_number')
            if mgr:
                if normalize_staff_id(mgr) == normalize_staff_id(sid):
                    problems.append(
                        "%s: manager_staff_number is self. Fix PMS reporting line." % sid)
                elif normalize_staff_id(mgr) not in known:
                    # Not blocking: employee syncs without a manager, to be set manually.
                    _logger.warning(
                        "KPRL KPI Store: %s: manager %r not found; "
                        "synced without manager (set manually).", sid, mgr)
        return problems

    def _sync_employee_record(self, rec, period=False, link_manager=True, perf_rec='same'):
        """Compatibility wrapper: see _apply_pms. Returns the kprl.employee."""
        perf_src = rec if (isinstance(perf_rec, str) and perf_rec == 'same') else perf_rec
        employee, _changes, _warnings = self._apply_pms(
            rec, perf_src, period, link_manager=link_manager)
        return employee

    _SYNC_LABELS = {
        'name': 'Name', 'work_email': 'Email', 'phone': 'Phone',
        'job_title': 'Job title', 'grade_id': 'Grade',
        'employment_date': 'Employment date', 'department_id': 'Department',
        'manager_id': 'Manager',
    }

    @api.model
    def _apply_pms(self, profile, perf_rec, period=False, link_manager=True):
        """THE one PMS sync (Fetch, Push to Performance and the employee's
        Sync Records all call this). PMS is the source of truth, keyed by Staff ID:
        a PMS value overwrites Odoo, a blank PMS value never erases Odoo data.

        profile  - PMS record richest in master data (name, department, grade...).
        perf_rec - the PMS record that belongs to `period` (scores), or None.
        Returns (kprl.employee, changes, warnings); the same lists are stored on
        the employee (pms_last_sync / pms_sync_note). Never touches Own Target,
        Own Sales, Own Retr or the KPI scores (typed in the Team Sheet)."""
        from .kprl_math import normalize_staff_id, check_staff_id, parse_pms_employment_date
        rec = profile or {}
        staff_id = normalize_staff_id(rec.get('employee_number'))
        if not staff_id:
            raise ValidationError('API record without employee_number; skipped.')
        try:
            check_staff_id(staff_id)
        except ValueError as exc:
            raise ValidationError(
                'PMS sent an invalid staff ID %r: %s' % (rec.get('employee_number'), exc))
        changes, warnings = [], []
        employee_name = rec.get('employee_name')
        # HR employee (matched by Staff ID)
        hr_employee = self.env['hr.employee'].search(self._staff_domain(staff_id), limit=1)
        if not hr_employee:
            hr_employee = self.env['hr.employee'].create(
                {'name': employee_name or staff_id, 'staff_id': staff_id})
        kprl_employee = self._find_kprl_employee(staff_id)
        incoming = {}
        if employee_name:
            incoming['name'] = employee_name
        if rec.get('work_email'):
            incoming['work_email'] = rec['work_email']
        if rec.get('phone'):
            incoming['phone'] = rec['phone']
        if rec.get('job_title'):
            incoming['job_title'] = rec['job_title']
        if rec.get('department_name'):
            _hr_dep, kprl_dep = self.get_department(rec['department_name'])
            incoming['department_id'] = kprl_dep
        hired = parse_pms_employment_date(rec.get('employment_date'))
        if hired:
            incoming['employment_date'] = hired
        elif rec.get('employment_date') not in (None, '', False):
            warnings.append('unparseable employment date %r kept existing' % rec.get('employment_date'))
        grade = self._grade_from_pms_record(rec)
        raw_grade = rec.get('grade_name') or rec.get('grade_code') or rec.get('grade') or rec.get('grade_level')
        if grade:
            incoming['grade_id'] = grade.id
        elif raw_grade:
            warnings.append('PMS grade %r does not match a workbook grade; grade unchanged' % raw_grade)
        # write / create the employee, recording what changed
        if kprl_employee:
            for fname, value in incoming.items():
                cur = kprl_employee[fname]
                cur_val = cur.id if hasattr(cur, 'id') else cur
                if cur_val != value and (cur_val or value):
                    label = self._SYNC_LABELS.get(fname, fname)
                    old = (cur.display_name if hasattr(cur, 'display_name') else cur) or 'empty'
                    changes.append('%s: %s -> %s' % (label, old, self._pretty(fname, value)))
            vals = dict(incoming, employee_id=hr_employee.id)
            kprl_employee.write(vals)
        else:
            kprl_employee = self.env['kprl.employee'].create(dict(
                incoming, name=incoming.get('name') or staff_id,
                employee_id=hr_employee.id, staff_id=staff_id))
            changes.append('Employee created from PMS')
        if not kprl_employee.grade_id:
            warnings.append('PMS sent no grade and the employee has none - grade '
                            'drives commission, fix it in PMS')
        # manager (PMS reporting line)
        emp_update_vals = []
        if rec.get('manager_staff_number') and link_manager:
            emp_manager = self._ensure_manager(rec.get('manager_staff_number'), kprl_employee.id)
            if emp_manager:
                emp_update_vals.append({'manager_id': emp_manager.id, 'employee_id': kprl_employee.id})
        # performance input of the period (PMS scores only)
        if period and perf_rec is not None:
            performance_input = self.env['kprl.performance.input'].search([
                ('employee_id', '=', kprl_employee.id),
                ('period_id', '=', period.id),
            ], limit=1)
            _pot, _cur, _behav25 = self._behaviour_scores_from_pms(perf_rec)
            vals = {
                'period_id': period.id,
                'employee_id': kprl_employee.id,
                'appraisal_score': perf_rec.get('average_aggregate', 0.0),
                'retain_score': perf_rec.get('overall_score', 0.0),
                'potential_assessment_score': _pot,
                'current_assessment_score': _cur,
                'team_pct': _behav25,
            }
            if performance_input:
                performance_input.with_context(skip_dept_kpi_refresh=True).write(vals)
                changes.append('Performance input %s updated' % period.name)
            else:
                self.env['kprl.performance.input'].with_context(
                    skip_dept_kpi_refresh=True).create(vals)
                changes.append('Performance input %s created' % period.name)
        elif period:
            warnings.append('PMS has no appraisal record for %s' % period.name)
        for emp_vals in emp_update_vals:
            emp = self.env['kprl.employee'].browse(emp_vals['employee_id'])
            if emp.manager_id.id != emp_vals['manager_id']:
                changes.append('Manager updated')
            emp.write({'manager_id': emp_vals['manager_id']})
        kprl_employee.write({
            'pms_last_sync': fields.Datetime.now(),
            'pms_sync_note': '\n'.join(
                (['Changed:'] + ['  ' + c for c in changes] if changes else ['No changes from PMS.'])
                + (['Attention:'] + ['  ' + w for w in warnings] if warnings else [])),
        })
        return kprl_employee, changes, warnings

    def _pretty(self, fname, value):
        if fname == 'grade_id':
            return self.env['kprl.grade'].browse(value).name
        if fname == 'department_id':
            return self.env['kprl.department'].browse(value).name
        return value

    def get_api_response_value(self):
        self.ensure_one()
        date_from = self.date_from.strftime("%Y-%m-%d") if self.date_from else None
        _result, raw_text, data, numbering = self._fetch_with_fallback(
            self.api_url, self.token, self.staff_id or False, date_from,
        )
        self.raw_result = (raw_text or "")[:5000]
        self._store_raw_response(raw_text)
        if not data:
            raise ValidationError(
                "No appraisal records found"
                + (f" for '{self.staff_id}'" if self.staff_id else "")
                + ". Fix the Staff ID to match PMS numbering. "
                + self._numbering_hint(numbering)
            )
        period = self.period_id or self.env['kprl.bonus.period'].search([
            ('date_start', '<=', self.date_from),
            ('date_end', '>=', self.date_from),
        ], limit=1)

        # if not period:
        #     raise ValidationError(
        #         'No bonus period found. Please set a Target Period on the KPI Store record '
        #         'or ensure a period exists that covers the Date From value.'
        #     )
        pass
        # problems = self._validate_batch_records(data)
        # if problems:
        #     raise ValidationError(
        #         "PMS sync blocked: fix these in PMS (or sync the listed managers first), "
        #         "then re-run. No records were written.\n- " + "\n- ".join(problems))
        
        self.kpi_store_line_ids.unlink()
        ok, skipped, errors = 0, 0, []
        stats = {'appraisal': 0, 'behaviour': 0, 'grade': 0, 'department': 0}
        synced = []
        # PMS can return several appraisals per person (one per quarter). Group them:
        # master data comes from the richest record, scores only from the record
        # that belongs to the target period.
        from .kprl_math import normalize_staff_id
        groups = {}
        quarter_counts = {}
        for rec in data:
            if not isinstance(rec, dict):
                skipped += 1
                continue
            label = str(rec.get('appraisal_year') or 'no quarter').upper()
            quarter_counts[label] = quarter_counts.get(label, 0) + 1
            key = normalize_staff_id(rec.get('employee_number')) or rec.get('employee_number')
            groups.setdefault(key, []).append(rec)
        no_period_record = 0
        for recs in groups.values():
            rec = self._profile_record(recs)
            perf_rec = self._pick_period_record(recs, period)
            if period and perf_rec is None:
                no_period_record += 1
            try:
                kprl_employee, _chg, _warn = self._apply_pms(
                    rec, perf_rec, period, link_manager=False)
                synced.append((kprl_employee, rec))
                score_rec = perf_rec if perf_rec is not None else {}
                _pot, _cur, _behav25 = self._behaviour_scores_from_pms(score_rec)
                self.env['kprl.kpi.store.line'].create({
                    'kpi_store_id': self.id,
                    'staff_id': rec.get('employee_number'),
                    'employee_id': kprl_employee.id,
                    'appraisal_score': score_rec.get('average_aggregate', 0.0),
                    'score_max': 100.0,
                    'appraisal_date': self.date_from or False,
                    'potential_assessment_score': _pot,
                    'current_assessment_score': _cur,
                    'behaviour_25': _behav25,
                    'appraisal_year': (perf_rec or {}).get('appraisal_year') or False,
                    'pms_profile_json': json.dumps(rec, default=str),
                    'pms_period_json': json.dumps(perf_rec, default=str) if perf_rec else False,
                    'pms_note': '\n'.join(_chg + ['! ' + w for w in _warn]),
                })
                ok += 1
                stats['appraisal'] += 1 if float(score_rec.get('average_aggregate') or 0.0) > 0 else 0
                stats['behaviour'] += 1 if _behav25 > 0 else 0
                stats['grade'] += 1 if kprl_employee.grade_id else 0
                stats['department'] += 1 if kprl_employee.department_id else 0
            except ValidationError as e:
                skipped += 1
                errors.append(str(e))
                _logger.warning(
                    "KPRL KPI Store: skipped record %s: %s",
                    (rec.get('employee_number') if isinstance(rec, dict) else '?'), e,
                )
                continue
        self.pms_overview = self._pms_overview_text(data, period)
        manager_cache = {}
        for kprl_employee, rec in synced:
            if rec.get('manager_staff_number'):
                mgr = self._ensure_manager(
                    rec.get('manager_staff_number'), kprl_employee.id,
                    batch=data, cache=manager_cache)
                if not mgr:
                    _logger.warning(
                        "KPRL KPI Store: staff %s: manager %r not found; "
                        "manager left unchanged (set manually).",
                        rec.get('employee_number'), rec.get('manager_staff_number'))
                elif (kprl_employee.manager_id.id or False) != mgr.id:
                    kprl_employee.write({'manager_id': mgr.id})
        if period:
            # Department KPI is computed here from the staff KPIs, never taken from PMS
            self.env['kprl.dept.kpi.multiplier'].refresh_from_staff(period)
        self.state = 'completed'
        msg = f'Fetched {ok} employee(s)' + (f', skipped {skipped}' if skipped else '')
        msg += (' | PMS data: appraisal for %(appraisal)d, behaviour for %(behaviour)d, '
                'grade for %(grade)d, department for %(department)d' % stats)
        msg += ' | PMS quarters in this pull: ' + ', '.join(
            '%s=%d' % (k, v) for k, v in sorted(quarter_counts.items()))
        if period:
            msg += ' | Performance Inputs written for %s (%d staff have no PMS record for it)' % (
                period.display_name, no_period_record)
        else:
            msg += (' | NO Target Period: Performance Inputs were NOT written. Set Target '
                    'Period (or a Date From inside the quarter), then fetch again or press '
                    'Push to Performance')
        self.result_message = msg
        if errors:
            _logger.info("KPRL KPI Store: skipped details=%s", errors[:5])
                    
    # def action_fetch_kpixxxx(self):
    #     for rec in self:
    #         icp = self.env['ir.config_parameter'].sudo()

    #         api_url = rec.api_url or icp.get_param(
    #             'kprl_kpi_store.api_url',
    #             'https://kachelan.odoo.com/api/pms/appraisal',
    #         )
    #         token = rec.token or icp.get_param('kprl_kpi_store.token', '')

    #         if not token:
    #             raise ValidationError(
    #                 'API token is required. Set it on the record or in '
    #                 'ir.config_parameter (kprl_kpi_store.token).'
    #             )
    #         if not rec.staff_id:
    #             raise ValidationError(
    #                 'Staff ID is required. Enter the employee_number '
    #                 '(e.g. KPRL/0016) to fetch.'
    #             )

    #         payload = {
    #             'employee_number': rec.staff_id,
    #             'date_from': str(rec.date_from) if rec.date_from else False,
    #         }

    #         headers = {
    #             'Authorization': f'Bearer {token}',
    #             'Content-Type': 'application/json',
    #         }

    #         try:
    #             _logger.info(
    #                 'KPI Store: Calling %s with payload %s', api_url, payload,
    #             )
    #             response = requests.post(
    #                 api_url,
    #                 json=payload,
    #                 headers=headers,
    #                 timeout=120,
    #             )
    #             response.raise_for_status()
    #             result = response.json()

    #             _logger.info('KPI Store: Response %s', result)

    #             rec.raw_result = json.dumps(result, indent=4)
    #             rec.get_response_value(result)

    #         except RequestException as e:
    #             _logger.exception('KPI Store API Error')
    #             raise ValidationError(
    #                 f'Unable to connect to Appraisal API.\n{str(e)}'
    #             )


    def action_push_to_performance(self):
        self.ensure_one()
        perf_model = self.env['kprl.performance.input'].with_context(
            skip_dept_kpi_refresh=True)
        pushed_periods = self.env['kprl.bonus.period']
        if not self.kpi_store_line_ids:
            return self._push_notification(
                'warning', 'Nothing to push',
                'There are no KPI Store lines. Fetch the data first.')
        created = updated = 0
        skipped = []   # lines without an employee
        filled = []    # employees whose missing data PMS filled
        no_grade = []  # still without a grade after the push
        failed = []    # (staff, reason)
        for line in self.kpi_store_line_ids:
            period = line.period_id or self.period_id
            if not period:
                raise ValidationError(
                    'Set a Target Period on the KPI Store record before '
                    'pushing to performance inputs.'
                )
            if not line.employee_id and not line.staff_id:
                skipped.append('?')
                continue
            try:
                with self.env.cr.savepoint():
                    profile = json.loads(line.pms_profile_json) if line.pms_profile_json else None
                    if profile:
                        # Staff ID is the key: re-apply the PMS profile + the period's
                        # appraisal, filling any employee data that is still missing.
                        period_rec = (json.loads(line.pms_period_json)
                                      if line.pms_period_json else None)
                        had_input = bool(perf_model.search_count([
                            ('employee_id', '=', line.employee_id.id),
                            ('period_id', '=', period.id)])) if line.employee_id else False
                        emp, chg, warn = self._apply_pms(
                            profile, period_rec, period, link_manager=True)
                        if line.employee_id != emp:
                            line.employee_id = emp.id
                        if period_rec is not None:
                            if had_input:
                                updated += 1
                            else:
                                created += 1
                        fills = [c for c in chg if not c.startswith('Performance input')]
                        if fills:
                            filled.append('%s (%d field(s))' % (emp.staff_id or emp.name, len(fills)))
                        if not emp.grade_id:
                            no_grade.append(emp.staff_id or emp.name)
                    else:
                        # Older line without a stored PMS payload: scores only, found by Staff ID.
                        emp = line.employee_id or self._find_kprl_employee(line.staff_id)
                        if not emp:
                            skipped.append(line.staff_id or '?')
                            continue
                        push_vals = {
                            'appraisal_score': line.appraisal_score,
                            'potential_assessment_score': line.potential_assessment_score,
                            'current_assessment_score': line.current_assessment_score,
                            'team_pct': line.behaviour_25,
                        }
                        existing = perf_model.search([
                            ('employee_id', '=', emp.id),
                            ('period_id', '=', period.id)], limit=1)
                        if existing:
                            existing.write(push_vals)
                            updated += 1
                        else:
                            perf_model.create(dict(push_vals, employee_id=emp.id,
                                                   period_id=period.id))
                            created += 1
                    pushed_periods |= period
            except Exception as exc:
                failed.append('%s: %s' % (
                    line.staff_id or line.employee_id.display_name, exc))
        if pushed_periods:
            # Department KPI = average of the department's staff KPIs (computed, not from PMS)
            self.env['kprl.dept.kpi.multiplier'].refresh_from_staff(pushed_periods)
        msg = '%d created, %d updated' % (created, updated)
        if skipped:
            msg += '; %d skipped (no matching employee: %s)' % (
                len(skipped), ', '.join(skipped[:10]) + (
                    '...' if len(skipped) > 10 else ''))
        if filled:
            msg += '; employee data updated from PMS for %d staff' % len(filled)
        if no_grade:
            msg += '; NO GRADE in PMS or Odoo for: %s' % (', '.join(no_grade[:10]) + (
                '...' if len(no_grade) > 10 else ''))
        if failed:
            msg += '; %d failed: %s' % (len(failed), ' | '.join(failed[:5]))
        if failed:
            kind, title = 'danger', 'Push to Performance finished with errors'
        elif skipped or no_grade:
            kind, title = 'warning', 'Pushed to Performance with warnings'
        else:
            kind, title = 'success', 'Pushed to Performance'
        return self._push_notification(kind, title, msg + ' (period %s).' % (
            self.period_id.display_name or 'per line'))

    def _push_notification(self, kind, title, message):
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'title': title, 'message': message, 'type': kind,
                       'sticky': kind != 'success'},
        }

    def action_reset(self):
        self.state = 'draft'


class KpiStoreLine(models.Model):
    _name = 'kprl.kpi.store.line'
    _description = 'KPI Store Line'
    _rec_name = 'employee_id'

    kpi_store_id = fields.Many2one(
        'kprl.kpi.store', string='KPI Store', required=True,
        ondelete='cascade',
    )
    staff_id = fields.Char(string='Staff ID')
    employee_id = fields.Many2one(
        'kprl.employee', string='Employee',
    )
    appraisal_score = fields.Float(
        string='Appraisal Score', digits=(5, 2),
    )
    score_max = fields.Float(
        string='Score Max', default=100.0,
    )
    appraisal_date = fields.Date(string='Appraisal Date')
    potential_assessment_score = fields.Float(
        string='Potential Assessment', digits=(5, 2),
    )
    current_assessment_score = fields.Float(
        string='Current Assessment', digits=(5, 2),
    )
    behaviour_25 = fields.Float(
        string='Behaviour (/25)', digits=(5, 2),
        help='Per-employee total: (potential + current) / 2, normalised to /25.',
    )
    period_id = fields.Many2one(
        'kprl.bonus.period', string='Period',
        related='kpi_store_id.period_id', store=True,
    )
    appraisal_year = fields.Char(string='PMS Quarter')
    pms_profile_json = fields.Text(string='PMS Profile (JSON)')
    pms_period_json = fields.Text(string='PMS Period Record (JSON)')
    pms_note = fields.Text(string='Sync Note')