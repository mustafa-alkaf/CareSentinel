# 0010: Prescribing checks run on the server, from a curated formulary, and every alert is stored

**Status:** Accepted (Phase 1)

## Context
Prescribing is where a clinic system can do the most good and the most harm. Allergy and interaction checking needs a drug knowledge base; the licensed ones (First Databank, Multum, BNF data) cost money, and the open identifier sets (RxNorm, dm+d) name drugs without saying how they interact. CareSentinel must stay free and local, and must not invent clinical facts.

Alert fatigue is the other half of the problem: when every prescription raises warnings, clinicians click through all of them, including the ones that matter. Alert burden and override rates are part of this project's evaluation.

## Decision
- A small **curated formulary** lives in [data/formulary](../../data/formulary): about 66 common primary-care medicines with their classes and products, and about 33 interaction rules taken from standard references. Drug codes are CareSentinel's own slugs; no licensed terminology is copied and no code is guessed. The file is validated when the API starts and in the test suite, so a broken rule set stops the API rather than weakening the checks.
- **The checks run on the server**, in one service, every time a prescription is written. The separate "check" endpoint only previews them for the dialog, and is never trusted: a client that skips it still gets the same checks.
- Three severities: `contraindicated` **refuses** the prescription, `major` needs a written reason, and `moderate` is shown for information only. Keeping most alerts at moderate is deliberate: a warning that cannot be ignored must be rare to stay meaningful.
- **Every alert is stored with the prescription**, including the overridden ones and the prescriber's reason, so alert burden, override rate and which rules fire can be measured later.
- Allergies are linked to a formulary drug or class when they are recorded, and the free text is matched against the formulary. A medication allergy that cannot be matched raises a moderate "check this yourself" alert rather than being silently ignored. Broad groupings such as "antibacterials" do not make one antibiotic allergy apply to all of them.
- Prescriptions are never deleted: they are stopped with a reason, or marked as entered in error ([ADR 0009](0009-clinical-record-is-append-only.md)).

## Consequences
- The checks are genuine but **narrow**: a medicine outside the formulary cannot be prescribed, and an interaction without a rule is not caught. The scope is stated in the formulary's README and on screen; this is a research and teaching system, not a prescribing aid.
- Clinical content is data, not code, so adding a rule needs no deployment of new logic, and the version that checked each prescription is recorded.
- Mapping the formulary to RxNorm or dm+d, and importing a published interaction set, are future work and would not change the service.
