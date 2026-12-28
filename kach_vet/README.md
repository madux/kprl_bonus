# KachCare

Animal-care app by Kachelan Pharma-Research Ltd, built as one Odoo 17 Community module (`kach_vet`).

| Surface | Where |
|---|---|
| Customer web app (OWL, PWA) | `/app` |
| Customer API | `/api/v1` |
| Staff and vet back office | the KachCare app in Odoo |
| Mobile app (React Native) | not built yet; will live in `kprl/kach_vet_mobile` |

Scope comes from the design and implementation plan (`.docx`). Feature specs and status are in `specs/`
(start at `specs/progress.md`); environment, commands and known traps are in `context/`.

## Roles (Settings > Users > KachCare)

| Role | Can |
|---|---|
| Staff | Customers, farms, animals, health records, reminders; read products and content |
| Sales rep | Staff, limited to own customers who agreed to be contacted (plus records they created); no vet cases |
| Veterinarian / technical | Staff, plus Ask a Vet cases assigned to them or unassigned |
| Content editor | Staff, plus drafting content and broadcasts |
| Technical / regulatory approver | Editor, plus approving products, content and recommendation rules |
| Manager | Everything, including broadcast approval, data requests, report export |

Customers are portal users. Record rules limit them to their own data.

## Rules built in

- Only *Approved* products and *Published* content reach customers; changing a medical field sends a product back to review.
- Accounts accept the Terms and Privacy Policy; marketing and analytics consent are optional and can be withdrawn.
- Only KPRL professionals reply to Ask a Vet cases.
- Recommendations come from approved rules only.

## Settings

Configuration > Settings (system administrator): reply-time targets, mortality alert thresholds, SMS limit and price,
contacts and links shown in the app.

## Tools

    python tools/check_names.py     # every CSS/JS name must start with kach_vet
    python tools/build_tokens.py    # design tokens -> SCSS and mobile theme

Run tests with `--test-tags /kach_vet` (see `context/codebase.md`).
