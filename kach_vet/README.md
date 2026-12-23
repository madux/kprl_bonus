# KACH VetCare: Odoo 17 back office (Phase 1)

KACH VetCare by Kachelan Pharma-Research Ltd. This module is the Odoo side of the platform:

    KACH VetCare mobile app  →  secure API / backend layer  →  Odoo 17 + kach_vet

The phone never talks to Odoo directly. The backend layer signs users in, then calls
`/kach_vet/api/v1` with an API key.

## Who does what (Settings › Users › KACH VetCare)

| Role | Can |
|---|---|
| Staff | Customers, farms, animals, health records, reminders; read products and content; raise consultations |
| Veterinarian / technical | Staff, plus Ask a Vet cases that are assigned to them or still unassigned |
| Content editor | Staff, plus drafting product information, FAQs, recommendation rules and Knowledge Centre content |
| Technical / regulatory approver | Editor, plus approving product information, publishing content and approving recommendation rules |
| Manager | Everything, including Analytics, Configuration and API clients |

A professional is an employee with **KACH VetCare › VetCare professional** switched on (tab on the employee form) and a linked user.

## Rules built in

- **Approved information only.** The app gets only products with status *Approved* and content with status *Published*.
  Changing any medical field (dosage, indications, withdrawal…) on an approved product sends it back to *In review*.
- **Consent first.** Every customer endpoint refuses customers who have not accepted the data protection agreement.
- **Ownership.** An animal, farm, case or reminder is only returned to the customer who owns it.
- **AI is not a vet.** Cases escalated from the future AI assistant arrive with `source = ai_escalation`.
  Only KPRL professionals reply to cases.
- **Recommendations are rules, not guesses.** Only approved *Recommendation rules* suggest products.

## API

Every call sends `X-KachVet-Key: <key>`. To get a key, go to Configuration › API clients › Generate new key. The key is shown once and stored only as a hash.
Bodies are JSON (`Content-Type: application/json`). Errors come back as `{"error": "..."}` with 400/401/403/404/409/413/415/422.
A failed call never leaves half its writes behind.

| Method | Path | Notes |
|---|---|---|
| GET | `/species`, `/topics` | Reference lists (species include breeds) |
| GET | `/products?category=&species=&q=&customer=&limit=&offset=` | Approved products; `q` is logged as a search |
| GET | `/products/<id>?customer=` | Full approved information, FAQs, related content; logged as a view |
| GET | `/articles?species=&topic=&type=&product=&q=` | Published Knowledge Centre content |
| GET | `/articles/<id>?customer=` | Full content; logged as a view |
| POST | `/customers` | `{name, phone|email, type, consent: true, state?, city?, business_name?}` → `{id}` |
| GET | `/customers/<id>` | Profile and counts |
| GET/POST | `/customers/<id>/animals` | POST `{name, species_id, breed_id?, sex?, birth_date?, weight?, farm_id?, allergies?}` |
| GET | `/customers/<id>/animals/<animal_id>` | With records and recommended products |
| GET/POST | `/customers/<id>/farms` | POST `{name, species_id, placed, placement_date?, production_stage?, city?, latitude?, longitude?}` |
| GET | `/customers/<id>/farms/<farm_id>` | With records |
| POST | `/customers/<id>/records` | `{type, animal_id|farm_id, date?, product_id?, dose?, count?, weight?, condition?, notes?, next_due?, attachments?}` |
| GET/POST | `/customers/<id>/consultations` | POST `{subject, description, animal_id?, farm_id?, urgency?, request_type?, channel?, product_id?, from_ai?, attachments?}` |
| GET | `/customers/<id>/consultations/<cid>` | With messages and prescription |
| POST | `/customers/<id>/consultations/<cid>/messages` | `{body, attachments?}` |
| GET | `/customers/<id>/reminders` | Open reminders |
| POST | `/customers/<id>/reminders/<rid>/done` | |
| GET | `/customers/<id>/notifications` | `{unread, items}` |
| POST | `/customers/<id>/notifications/read` | `{ids?}`; all if omitted |
| POST | `/events` | `{type: app_open|search|question, customer_id?, query?, species_id?, platform?}` |

`attachments` is a list of `{name, mimetype, data}` with `data` in base64, 15 MB each.

## Reminders

A health record with a *Next due* date creates a reminder. A closed consultation with a follow-up date creates one too.
The daily job *KACH VetCare: send care reminders* turns each one into an app notification
`notify_days_before` days ahead.

## Phases 2 to 4 (not in this module yet)

E-commerce (cart, Odoo sales orders, delivery), appointments, the AI assistant with RAG, video consultation.
The data model leaves room for them: consultations already carry `channel` and `source`, and events already log product interest.
