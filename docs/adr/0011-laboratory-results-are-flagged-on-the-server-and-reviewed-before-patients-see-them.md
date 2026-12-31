# 0011: Laboratory results are flagged on the server and reviewed before patients see them

**Status:** Accepted (Phase 1)

## Context
A result is only useful next to the range it should be compared with, and those ranges differ by sex, age, method and laboratory. Letting the browser decide what counts as abnormal would put clinical logic where it cannot be tested or audited, and would silently change old results whenever the ranges changed.

Giving patients their results immediately is the other risk. An unexplained critical potassium, or an HbA1c that means a new diagnosis of diabetes, should not reach someone before their clinician has seen it.

## Decision
- A small **curated catalogue** lives in [data/labs](../../data/labs): nine common primary-care panels with their analytes, units, reference ranges and critical values. It is validated when the API starts and in the test suite.
- **The server flags every result** when it is recorded, against the range that applies to that patient (sex at birth and age), and **stores the range with the result**. A result therefore always reads as it did when it was recorded. Values at or beyond a critical limit are flagged apart from ordinary high and low ones.
- Test codes are CareSentinel's own. **No LOINC code is written from memory**: mapping needs the LOINC release and its licence terms, and a wrong code is worse than none ([ADR 0010](0010-prescribing-checks-run-on-the-server.md) takes the same line on drug codes).
- **A doctor reviews results before the patient sees them.** Until the review, the results are visible to the clinic only, and the patient's timeline does not mention them. The review records who, when and an optional comment that the patient reads with the results.
- Unreviewed results appear on a **worklist** ordered by severity, so a critical value is not buried behind routine ones. Seeing that a result is waiting needs no care relationship; opening the record still does ([ADR 0008](0008-clinical-access-needs-a-care-relationship.md)).
- Results are never changed: a wrong one is marked as entered in error and leaves the record ([ADR 0009](0009-clinical-record-is-append-only.md)). A whole request can be cancelled with a reason while it is still open.

## Consequences
- Abnormal and critical results are consistent everywhere they appear, and can be counted for the research in later phases.
- The reference ranges are **teaching values, not any particular laboratory's**. The catalogue's README says so, and the flags must not be read as clinical advice.
- A result waits for a human review, so a patient may see nothing for a while. That is the intended trade-off; the worklist exists to keep that wait short.
- Results are entered by hand in the app. A real interface (HL7 v2 or FHIR DiagnosticReport) would replace that step without changing the flagging or review rules.
