# Stage 3 — Curated Train Classification Reconciliation Report

## A. Executive Summary
- **Total unique curated records reviewed**: 378 (100% mutually exclusive across the 7 categories; 0 duplicate train numbers).
- **Officially confirmed (`HIGH` / `ACTIVE`)**: 219 (`Vande Bharat: 161`, `Duronto: 28`, `Shatabdi: 20`, `Jan Shatabdi: 10`).
- **Partially supported (`MEDIUM` / `ACTIVE`, resolves to `Others` in UI until direct official confirmation)**: 157.
- **Discontinued (`UNVERIFIED`, resolves to `Others`)**: 2 (`05697`, `05698`).
- **Substantive data corrections**: 6 (`22447`, `22926`, `05697`, `05698`, `12047`, `12048`).
- **Legacy `02xxx` special numbers flagged for verification**: `02423`, `02424`, `02435`, `02436`.

## B. Category-Wise Reconciliation
| Category | Existing | Confirmed HIGH | Partially Supported MEDIUM | Requiring Correction/Downgrade | Requiring Removal | Additional Verification Needed |
|---|---:|---:|---:|---:|---:|---:|
| Vande Bharat | 162 | 161 | 1 | 2 | 0 | 1 |
| Rajdhani | 52 | 0 | 52 | 52 | 0 | 52 |
| Shatabdi | 34 | 20 | 12 | 14 | 0 | 12 |
| Duronto | 50 | 28 | 22 | 22 | 0 | 22 |
| Jan Shatabdi | 40 | 10 | 30 | 32 | 2 | 30 |
| Sampark Kranti | 40 | 0 | 40 | 40 | 0 | 40 |
| Others | 0 | 0 | 0 | 2 | 0 | 2 |

## C. Train-by-Train Substantive Correction Table
| Train No | Existing Name | Corrected Name | Existing Category | Proposed Category | Evidence Level | Reason |
|---|---|---|---|---|---|---|
| 22447 | Khajuraho - Hazrat Nizamuddin / Amb Andaura Vande Bharat (Number Conflict) | New Delhi - Amb Andaura Vande Bharat Express | Vande Bharat (UNCERTAIN/UNVERIFIED) | Vande Bharat (ACTIVE/HIGH) | HIGH (OFFICIALLY_CONFIRMED) | Confirmed by PIB official release as India's 4th Vande Bharat Express (pair of 22448); legacy TrainCatalogue held superseded Khajuraho-NZM entry. |
| 22926 | Paschim Express / Okha - Ahmedabad Vande Bharat (Number Conflict) | Okha - Sabarmati (Ahmedabad) Vande Bharat Express | Vande Bharat (UNCERTAIN/UNVERIFIED) | Vande Bharat (ACTIVE/MEDIUM -> Others in UI) | MEDIUM (PARTIALLY_SUPPORTED) | Legacy TrainCatalogue had incorrect Paschim Express (which is 12925/12926). Upgraded from UNVERIFIED to MEDIUM; still resolves to Others until direct official confirmation. |
| 05697 | Hill Queen Express | Hill Queen Express | Jan Shatabdi (UNCERTAIN/UNVERIFIED) | Others (DISCONTINUED/UNVERIFIED) | DISCONTINUED | Historical MG train prior to Broad Gauge conversion; not an active Jan Shatabdi Express. |
| 05698 | Hill Queen Express | Hill Queen Express | Jan Shatabdi (UNCERTAIN/UNVERIFIED) | Others (DISCONTINUED/UNVERIFIED) | DISCONTINUED | Historical MG train prior to Broad Gauge conversion; not an active Jan Shatabdi Express. |
| 12047 | New Delhi - Firozpur Cantt Shatabdi Express | Guwahati - North Lakhimpur Jan Shatabdi Express | Shatabdi (ACTIVE/HIGH) | Jan Shatabdi (ACTIVE/MEDIUM -> Others in UI) | MEDIUM (CONFLICTING_EVIDENCE_CORRECTED) | Previously misclassified as Firozpur Shatabdi; 12047 operates as Guwahati-North Lakhimpur Jan Shatabdi. |
| 12048 | Firozpur Cantt - New Delhi Shatabdi Express | North Lakhimpur - Guwahati Jan Shatabdi Express | Shatabdi (ACTIVE/HIGH) | Jan Shatabdi (ACTIVE/MEDIUM -> Others in UI) | MEDIUM (CONFLICTING_EVIDENCE_CORRECTED) | Previously misclassified as Firozpur Shatabdi; 12048 operates as North Lakhimpur-Guwahati Jan Shatabdi. |

## D. Unresolved & Flagged Records
Plus all 157 `MEDIUM`-confidence records listed individually in `backend/data/stage3_reconciliation_review.json` (`medium_confidence_individual_reviews`).

| Train No | Issue | Current Disposition |
|---|---|---|
| 22926 | Awaiting direct PIB/IR document confirming Okha-Sabarmati Vande Bharat | MEDIUM -> Others |
| 12047 | Awaiting direct IR confirmation of Guwahati-North Lakhimpur Jan Shatabdi | MEDIUM -> Others |
| 12048 | Awaiting direct IR confirmation of North Lakhimpur-Guwahati Jan Shatabdi | MEDIUM -> Others |
| 02423 | Legacy 02xxx special numbering for Dibrugarh Rajdhani (potential duplicate of 12423/20503/20505) | MEDIUM -> Others |
| 02424 | Legacy 02xxx special numbering for Dibrugarh Rajdhani (potential duplicate of 12424/20504/20506) | MEDIUM -> Others |
| 02435 | Legacy 02xxx special numbering for Dibrugarh Rajdhani (potential duplicate) | MEDIUM -> Others |
| 02436 | Legacy 02xxx special numbering for Dibrugarh Rajdhani (potential duplicate) | MEDIUM -> Others |
| 05697 | Discontinued historical Meter Gauge Hill Queen Express | DISCONTINUED/UNVERIFIED -> Others |
| 05698 | Discontinued historical Meter Gauge Hill Queen Express | DISCONTINUED/UNVERIFIED -> Others |

## E. Final Proposed Approved Dataset
- Stored in `backend/data/curated_train_classification_proposed.json` and embedded in `backend/data/stage3_reconciliation_review.json`.
- Note: In `curated_train_classification_proposed.json`, the 157 `MEDIUM` records remain `ACTIVE` with `confidence: MEDIUM`, so the application automatically routes them to `Others` until directly confirmed by an official Indian Railways / TAG 2026 source.

## F. Data Integrity Findings
1. **Legacy `02xxx` special Rajdhani numbers (`02423/02424`, `02435/02436`)**: Present in `indian_railway_data_mit` alongside regular `12423/12424` Dibrugarh Rajdhani numbers; likely COVID-era special numbers that should be verified or retired.
2. **Erroneous `12047/12048` Shatabdi entry**: Stage 2 caught that `12047/12048` is Guwahati–North Lakhimpur Jan Shatabdi Express, not Firozpur Shatabdi.
3. **Historical MG `05697/05698` Hill Queen Express**: Confirmed discontinued Meter Gauge service; must be marked `DISCONTINUED` / `Others`.
4. **8 missing `TrainCatalogue` services**: `12047/12048`, `20501/20502`, `22201/22202`, `22221/22222` are absent from `TrainCatalogue` (`indian_railway_data_mit`). All 8 are active services in secondary/Wikipedia sources, kept at `MEDIUM` until direct official IR confirmation.

## G. Recommendation for Stage 4
- **Ready for human review/approval** with one explicit product trade-off: applying `curated_train_classification_proposed.json` immediately drops `Rajdhani` (`52`) and `Sampark Kranti` (`40`) to `0` active `HIGH` filters on the Live Map until their official `indianrail.gov.in` / TAG 2026 train-number tables are directly verified and promoted from `MEDIUM` to `HIGH`.