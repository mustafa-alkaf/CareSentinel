# 0012: Red-flag rules run before any model, in three-valued logic

**Status:** Accepted (Phase 2)

## Context
RQ1 asks whether a locally-hosted pipeline can match published symptom-checker triage accuracy **while keeping under-triage near zero**. Under-triage — sending an emergency to self-care — is the failure that harms people, and it is exactly the failure a probabilistic model makes silently: a linear SVC trained on the public symptom-disease dataset ([docs/baseline-model.md](../baseline-model.md)) returns one condition with no probability, no abstention and no urgency at all.

A model also cannot be reviewed by a clinician. "Does this weight vector catch meningitis?" is not a question anybody can answer, whereas "fever with a stiff neck is an emergency" is a sentence a clinician either agrees with or corrects.

The third problem is missing information. Most of what a triage rule needs has usually not been asked yet. Treating an unasked question as "no" is how a rule-based system under-triages: *no non-blanching rash recorded* becomes *no rash*, and the rule never fires.

## Decision
- A **deterministic rule engine runs first**, on every presentation, before any model. It is the only stage allowed to raise urgency on its own, and nothing downstream may lower what it raised.
- Rules live in **reviewable YAML**, not in code: [data/triage/red-flags.yaml](../../data/triage/red-flags.yaml), 47 rules, each with a title, a category, a plain-language rationale, the advice it gives, and a named public source. The version is recorded with every result.
- The file is **validated when the API starts**, as the formulary and the lab catalogue are ([ADR 0010](0010-prescribing-checks-run-on-the-server.md), [ADR 0011](0011-laboratory-results-are-flagged-on-the-server-and-reviewed-before-patients-see-them.md)). A typo in a symptom name stops the application rather than quietly switching a safety control off. Validation also rejects vocabulary no rule uses, and a threshold outside its measurement's plausible range.
- **Rules may only raise `urgent` or `emergency`.** A red flag escalates; it never reassures. Deciding between routine and self-care is the model's job and the clinician's, not a rule's.
- Conditions are evaluated in **three-valued (Kleene) logic**. Something nobody has asked about is *unknown*, never false. A rule therefore has three outcomes, all of them reported:
  - **fired**, and the highest level among the fired rules is the result;
  - **undecided**, when an answer could still raise the level — reported with the questions that would settle it, most urgent first, preferring those that would settle a rule already part-way matched;
  - **not engaged**, when the rule is false or nothing in it matches.
- A symptom history counts as closed only when the caller says so. A free-text complaint and a clinic record both leave it **open**, so an unrecorded symptom leaves its rules undecided rather than cleared.
- A measurement outside its declared plausible range is **dropped, not used**: a mistyped reading must not fire a rule, and must not silence one either. What was dropped is reported.
- A condition that fails to parse is built as something that **can never be true**, so a file that somehow got past validation still cannot make a rule fire by accident.

## Consequences
- The safety layer is testable the way a clinician thinks: scenario by scenario. The suite asserts each clinical scenario reaches its level, that each rule *can* be satisfied by its own conditions, and that rules with age bounds do not fire outside them.
- The "undecided" list is not a by-product: it is the input to the adaptive symptom interview in Phase 3. The engine already answers "what should I ask next?", ranked by how much the answer could change.
- With little recorded, almost everything is undecided, which is honest but unhelpful on its own. The engine therefore separates rules that are already part-way matched from rules nothing in the presentation touches, and reports the first group. Demographic bounds (age thresholds) count as matched parts, so an older adult shows several suspected-cancer rules as part-way matched; the question ranking puts the symptom questions first regardless.
- Over-triage rises. A rule set written to miss nothing will send people for assessment who did not need it, and E1 measures that cost explicitly alongside under-triage.
- The rules are **teaching material**. They cite public guidance but simplify it, no clinician has signed them off, and the file's own notice travels with every result.
- Keeping rules out of code costs a parser and a validator — about 400 lines — and repays it by making the safety layer something a clinician can read and a thesis can print.
