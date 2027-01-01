# 0017: The model neither chooses nor words an interview question

**Status:** Accepted (Phase 3)

## Context
An adaptive symptom interview is the obvious thing to build with a language model. Describe the problem in your own words, and it asks sensible follow-up questions until it knows enough. Every demonstration of this works, and the reason it works is the reason not to ship it: a model is very good at producing questions that *sound* like the right questions.

Three things go wrong, and none of them are visible in a demonstration.

The first is **drift**. If a model chooses the next question, the question set changes with the model, the prompt, the temperature and the phrasing of the complaint. The same person describing the same problem twice gets two different interviews, and there is no version to pin, nothing to review, and no way to replay a past interview to find out why it asked what it asked.

The second is **wording**. The questions in [`red-flags.yaml`](../../data/triage/red-flags.yaml) are written for the person answering them, and those exact words are what the rule was reviewed against. "Are you too breathless to finish a sentence?" is a reviewed threshold in a sentence. A model rephrasing it to "are you quite breathless?" has quietly changed what the rule means while leaving the rule untouched — a change to clinical logic made in the presentation layer, by something that does not know it made one.

The third is **the unreviewed question**. Even a model used only to soften the interview will, given the chance, ask something of its own. A question nobody reviewed, whose answer no rule is waiting for, costs one of the few questions a frightened person will answer carefully.

Against all that, there *is* something a model is genuinely better at than anything else available: reading "I've had a crushing pain in my chest for half an hour and I feel sick" and naming it as `chest_pain`, `pain_radiating_to_arm_or_jaw` and `nausea`. That is translation, not judgement.

## Decision
**The rules choose the question and the rule file words it. The model is used only to read the opening complaint, and to write one sentence that cannot be a question.**

- **What to ask** comes from `triage.assess`, which already returns every fact that would decide an undecided rule, ordered by the urgency of the rule waiting on it, then by whether that rule is part-way matched, then by how many rules the answer would unblock ([ADR 0012](0012-red-flag-rules-run-before-any-model.md)). That ordering is deterministic, reviewed and replayable.
- **How to ask it** is the `question` field in the rule file, verbatim. Never paraphrased, never shortened, never translated at runtime.
- **The model reads the complaint** into the rule set's vocabulary, and is fenced on the way out: a name it returns that the rules do not declare is dropped and reported as unrecognised, and a name it puts in both the present and denied lists is dropped from both. Nothing it invents reaches a rule.
- **The model may add one sentence** of acknowledgement above the question. It is checked for a question mark and discarded if it has one. It can be warm; it cannot ask anything.
- **Who is answering decides what may be asked.** Whether a person can report an observation themselves is declared beside that observation in the rule file — an age or a duration can be, a blood pressure cannot — and defaults to no. A patient is therefore never asked for a measurement nobody took, and what could not be asked is reported rather than treated as normal.
- **There is no interview session on the server.** Each turn carries the whole transcript; the next question is a pure function of it.

## Consequences
- An interview is reproducible from its transcript alone. The same transcript gives the same question, in any version of the system with the same ruleset version — which is what lets one be replayed in a test, measured in an experiment, or explained to somebody asking why they were asked about their jaw.
- The feature works with no model installed. Without one the complaint is matched word by word instead of read, which is weaker and is labelled as weaker, and the questions are unaffected. A patient-facing feature that stops working when a model is missing is not a patient-facing feature.
- Nothing is stored. A half-finished interview cannot be left in a table with somebody's symptoms in it, waiting to expire, and there is no interview to leak.
- **`history_is_complete` is claimed in exactly one situation.** Telling the rules the symptom history is complete turns every unasked symptom from unknown into absent, which lets them decide things they could not decide before ([ADR 0012](0012-red-flag-rules-run-before-any-model.md)). It is therefore claimed only when every askable question was asked — never at the question cap, and never on an emergency. An emergency is the trap: when a rule fires the engine stops proposing questions, so "no questions left" is true of every emergency and says nothing at all about the history. Reading it as completeness would turn four answers into a systematic history.
- The cost is that the interview is only as good as the rule set. It cannot ask a question nobody wrote, it cannot follow a thread the rules do not model, and it will ask about a jaw to settle a rule that a clinician would have ruled out on sight. That is a limit worth having: a question set that can be reviewed, diffed and pinned beats one that is merely cleverer.
- Mapping the interview's output onto the 132-symptom classifier vocabulary is left for the triage pipeline, which already accepts symptoms from elsewhere.
