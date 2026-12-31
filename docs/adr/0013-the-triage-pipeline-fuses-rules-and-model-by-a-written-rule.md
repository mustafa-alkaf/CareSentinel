# 0013: The triage pipeline fuses rules and model by a written rule, and abstention is not reassurance

**Status:** Accepted (Phase 2)

## Context
[ADR 0012](0012-red-flag-rules-run-before-any-model.md) put a deterministic rule engine in front of every model. That leaves the question it does not answer: what happens when no rule fires. Something has to decide the level, and if that decision lives inside whichever stage happens to answer, it cannot be reviewed, measured or changed.

Two specific problems make the obvious answers wrong:

- **A classifier returns a condition, not an urgency.** It cannot be compared with a triage system at all until each condition has a default urgency, and once it does, taking the urgency of the *top* condition throws away the rest of the differential — which is where the dangerous possibility usually sits.
- **"I don't know" is not "you are well."** A model with no confident answer that returns `routine` has turned its own ignorance into reassurance, and E1 shows it is the single largest source of critical under-triage in the model-only arm.

## Decision
One pipeline, with the fusion rule written down ([triage_pipeline.py](../../apps/api/app/services/triage_pipeline.py)), and the experiment's arms as **configurations** of it rather than separate code paths:

1. **A red flag that fires decides the level.** Nothing downstream may lower it.
2. **Otherwise the model answers from its whole differential, not its top answer.** The level is the most urgent among the candidates it gives real weight to (probability ≥ 0.10), because the urgency of a differential is set by the worst thing it could plausibly be. A likely cold beside a possible heart attack is still a possible heart attack.
3. **Abstention lands at "needs to be seen in the next few days", never routine.** The same floor applies when the model names a condition the urgency map does not cover: an unmapped answer is an answer nobody can act on.
4. **Optionally, an unanswered emergency rule puts a floor of *urgent* under the result.** Urgent, not emergency: nobody has established that the rule is true, only that it has not been ruled out. Whether that trade is worth its over-triage is measured, not assumed, which is why it is an arm of E1 and is **off** by default.
5. Each condition's default urgency lives in reviewable data ([data/triage/condition-urgency.yaml](../../data/triage/condition-urgency.yaml)), with a sentence of reasoning per condition, validated on load against the model's own class labels so a gap cannot silently under-triage.

## Consequences
- The arms of E1 differ in configuration, so a result cannot come from an arm having quietly different logic. Adding Phase 3's grounded model means adding a ranker, not a pipeline.
- Rule 2 costs over-triage by design, and E1 measures it: the hybrid over-triages 9.8% of vignettes while under-triaging none.
- Rule 3 makes abstention visibly expensive. The retrained model abstains more than the baseline because its probabilities are better calibrated, and that is what makes it the *worse* triager despite being the better diagnoser — a result worth having, and one the pipeline would have hidden if abstention had fallen to routine.
- A decision is traceable: every result records what decided it (`red_flag`, `model`, `abstention`, `safety_net`, `default`), which rules fired, and the differential it saw.
- The urgency map is a simplification of something real clinicians argue about, and it cannot carry severity: the severe-asthma vignette in E1 exists to show that the *diagnosis* is urgent while *that presentation of it* is an emergency. Severity stays the rules' job.
- Used alone, the rules let everything they do not catch fall through to `routine`. That is stated rather than patched, because it is what makes the rules a filter and not a triage system, and E1 counts what it costs.
