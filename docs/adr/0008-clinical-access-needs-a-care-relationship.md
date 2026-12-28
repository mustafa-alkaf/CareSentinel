# 0008: Clinical records need a care relationship, with audited emergency access

**Status:** Accepted (Phase 1)

## Context
A role check alone ("is this user a doctor?") lets every doctor read every patient's notes, diagnoses and allergies. Real clinics restrict records to the people treating the patient, but they cannot lock a clinician out in an emergency. The usual answer is *break the glass*: access outside the care team is allowed, but it must be justified, time-limited and reviewed.

## Decision
- **Doctors** may open a patient's clinical record when they have, or had, a non-cancelled appointment or visit with that patient.
- **Nurses** may open it on a day the patient has a non-cancelled appointment (the clinic's local date), which covers triage without giving nurses a permanent view of every past patient.
- Otherwise a doctor or nurse may request **emergency access**: a written reason of at least 15 characters, valid for 4 hours, recorded with who, when and why. Requesting again while a grant is active returns the existing grant.
- Receptionists, clinic administrators and analysts never see clinical content. Administrators review emergency grants (`GET /api/v1/audit/emergency-access`), not the records themselves.
- Patients read their own signed record through `/api/v1/patients/me/...`, never through another patient's id.
- A refusal returns 403 with the header `X-Emergency-Access: available` when the caller may break the glass, so the web app can offer the request form instead of a dead end.
- The rule lives in one service (`app/services/clinical_access.py`) that every clinical endpoint calls. A refused change rolls the database session back before the error is returned.

## Consequences
- Access to every record is explainable: either a care relationship, or a dated, justified emergency grant that someone reviews.
- A clinician covering a colleague without an appointment must break the glass. That is intentional friction; a "covering for" relationship can be added later if it proves too frequent.
- Every clinical endpoint costs one or two extra indexed queries. That is negligible at clinic scale.
