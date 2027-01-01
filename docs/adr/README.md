# Architecture decision records

Short records of significant decisions: the context, the decision, and its consequences. A record is never edited after acceptance; a new record supersedes it.

| # | Decision | Status |
|---|---|---|
| [0001](0001-monorepo-and-modular-monolith.md) | Monorepo with a modular-monolith core API | Accepted |
| [0002](0002-keycloak-for-identity.md) | Keycloak (OIDC) for identity and roles | Accepted |
| [0003](0003-audit-every-authenticated-request.md) | Audit every authenticated request in middleware | Accepted |
| [0004](0004-local-open-models-only.md) | Local open models only for AI features | Accepted |
| [0005](0005-postgres-with-pgvector.md) | PostgreSQL with pgvector as the single database | Accepted |
| [0006](0006-live-queue-signals-without-patient-data.md) | Live queue: WebSocket signals that carry no patient data | Accepted |
| [0007](0007-browser-tests-sign-their-own-tokens.md) | Browser tests sign their own tokens with throwaway keys | Accepted |
| [0008](0008-clinical-access-needs-a-care-relationship.md) | Clinical records need a care relationship, with audited emergency access | Accepted |
| [0009](0009-clinical-record-is-append-only.md) | The clinical record is append-only, and NEWS2 is stored when vitals are recorded | Accepted |
| [0010](0010-prescribing-checks-run-on-the-server.md) | Prescribing checks run on the server, from a curated formulary, and every alert is stored | Accepted |
| [0011](0011-laboratory-results-are-flagged-on-the-server-and-reviewed-before-patients-see-them.md) | Laboratory results are flagged on the server and reviewed before patients see them | Accepted |
| [0012](0012-red-flag-rules-run-before-any-model.md) | Red-flag rules run before any model, in three-valued logic | Accepted |
| [0013](0013-the-triage-pipeline-fuses-rules-and-model-by-a-written-rule.md) | The triage pipeline fuses rules and model by a written rule, and abstention is not reassurance | Accepted |
| [0014](0014-every-model-call-goes-through-one-gateway.md) | Every language-model call goes through one gateway, and an answer says where it came from | Accepted |
| [0015](0015-retrieval-is-hybrid-and-exact.md) | Retrieval is hybrid and exact, and ranks in the application | Accepted |
| [0016](0016-an-answer-is-shown-with-what-it-rests-on.md) | An answer is shown with what it rests on, or it is not shown | Accepted |
| [0017](0017-the-model-neither-chooses-nor-words-a-question.md) | The model neither chooses nor words an interview question | Accepted |
| [0018](0018-an-explanation-cannot-change-the-decision-it-explains.md) | An explanation cannot change the decision it explains | Accepted |
| [0019](0019-a-surveillance-event-carries-no-way-back-to-the-patient.md) | A surveillance event carries no way back to the patient | Accepted |
| [0020](0020-detection-runs-on-true-counts-and-suppression-happens-on-publication.md) | Detection runs on true counts, and suppression happens on publication | Accepted |
| [0021](0021-a-signal-is-a-record-of-what-a-method-said.md) | A signal is a record of what a method said, not a claim about an outbreak | Accepted |
| [0022](0022-the-permission-table-is-read-off-the-api-not-written-beside-it.md) | The permission table is read off the API, not written beside it | Accepted |
| [0023](0023-a-cached-answer-is-keyed-on-the-data-it-was-computed-from.md) | A cached answer is keyed on the data it was computed from | Accepted |
