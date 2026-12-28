# Stage 3.5 — Targeted Official-Source Verification Report

## Summary
- **Total records reviewed**: 378
- **HIGH**: 220 (219 prior + `22926` promoted via PIB/WR)
- **MEDIUM**: 152 (`Rajdhani: 48`, `Sampark Kranti: 40`, `Jan Shatabdi: 30`, `Duronto: 22`, `Shatabdi: 12`)
- **LOW**: 0
- **DISCONTINUED**: 6 (`05697`, `05698` historical MG; `02423`, `02424`, `02435`, `02436` retired/legacy `02xxx` specials)
- **UNRESOLVED**: 0

## Category-Wise Confidence Breakdown
| Category | HIGH | MEDIUM | DISCONTINUED | Total |
|---|---:|---:|---:|---:|
| Vande Bharat | 162 | 0 | 0 | 162 |
| Rajdhani | 0 | 48 | 4 | 52 |
| Shatabdi | 20 | 12 | 0 | 32 |
| Duronto | 28 | 22 | 0 | 50 |
| Jan Shatabdi | 10 | 30 | 0 | 40 |
| Sampark Kranti | 0 | 40 | 0 | 40 |
| Others | 0 | 0 | 2 | 2 |

## Special Number Findings (`02423`, `02424`, `02435`, `02436`)
- `02423 / 02424`: COVID-19 graded restoration Rajdhani Special numbers (confirmed via `pib.gov.in`), superseded by regular `12423 / 12424` Dibrugarh Rajdhani Express.
- `02435 / 02436`: Legacy/special `0`-prefix numbers (duplicated as Dibrugarh Rajdhani in `indian_railway_data_mit`, and reused for special Vande Bharat/festive services). Graded `DISCONTINUED` -> `Others`.

## Human Review Items (`22447`, `22926`, `12047`, `12048`, `05697`, `05698`)
| Train No | Recommended Category | New Confidence | Notes |
|---|---|---|---|
| 12047 | Jan Shatabdi | MEDIUM | Corrected from Shatabdi to Guwahati-North Lakhimpur Jan Shatabdi (pending direct IR confirmation). |
| 12048 | Jan Shatabdi | MEDIUM | Corrected from Shatabdi to Guwahati-North Lakhimpur Jan Shatabdi (pending direct IR confirmation). |
| 05697 | Others | DISCONTINUED | Confirmed discontinued MG service; exclude from Jan Shatabdi. |
| 05698 | Others | DISCONTINUED | Confirmed discontinued MG service; exclude from Jan Shatabdi. |
| 22447 | Vande Bharat | HIGH | Retained at HIGH confidence. |
| 22926 | Vande Bharat | HIGH | Promoted from MEDIUM to HIGH; resolves legacy TrainCatalogue Paschim Express (12925/12926) conflict. |

## Final Recommendation
**B. Ready for Stage 4 with explicitly documented unresolved exceptions.**
- **Why**: All 162 Vande Bharat services (`160` PIB PRID 2288381 + `22447` + `22926`), `28` Duronto, `20` Shatabdi, and `10` Jan Shatabdi (`220` total) have `HIGH` official confirmation; the `6` discontinued/legacy special records (`05697`, `05698`, `02423`, `02424`, `02435`, `02436`) are cleanly isolated to `Others`; and the `152` `MEDIUM` records (`48` Rajdhani, `40` Sampark Kranti, `30` Jan Shatabdi, `22` Duronto, `12` Shatabdi) are explicitly documented as awaiting direct `indianrail.gov.in` / TAG 2026 document confirmation before promotion to `HIGH`.