# 0009: The clinical record is append-only, and NEWS2 is stored when vitals are recorded

**Status:** Accepted (Phase 1)

## Context
A clinical record is evidence of what a clinician knew and decided at the time. Silently editing or deleting entries afterwards destroys that, and it would also corrupt the research data that later phases derive from visits. Early-warning scores have the same problem: recomputing them on read with a later version of the rules would change history.

## Decision
- **Notes** are private drafts (one per author per visit) until signed. A signed note is immutable; corrections are signed **addenda** linked to it. Only an unsigned draft can be deleted.
- **Diagnoses, vitals and allergies** are never deleted. A mistake is marked `entered_in_error` and disappears from the problem list, the timeline and the patient's view, but stays in the database.
- A visit has at most one primary diagnosis, which is enforced by a partial unique index as well as by the service. Acute diagnoses resolve when the visit is completed; chronic ones stay on the problem list. A doctor cannot complete a visit while they have an unsigned draft.
- **NEWS2** (Royal College of Physicians, 2017, SpO2 scale 1) is calculated when vitals are recorded and stored with them: score, risk band and an explanatory note. It needs all seven parameters and is not calculated for patients under 16, for whom adult thresholds do not apply.
- Diagnosis codes come from the public-domain **ICD-10-CM** release (CDC/NCHS), imported in full. Only billable codes can be recorded, not category headings.

## Consequences
- The record, and every report built from it, can be reproduced as it stood on any date.
- Storage grows with corrections. That is negligible, and it is how clinical systems normally behave.
- The UI must show the state clearly (draft, signed, addendum, entered in error). The web app labels each.
- If the scoring rules ever change, stored scores keep the value they had when recorded. Telling the two versions apart would then need a scoring-version column, which does not exist yet.
