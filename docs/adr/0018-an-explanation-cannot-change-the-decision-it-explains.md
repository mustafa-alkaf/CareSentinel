# 0018: An explanation cannot change the decision it explains

**Status:** Accepted (Phase 3)

## Context
By the time a triage decision exists, three things have run: the red-flag rules, the calibrated classifier, and the fusion rule that turns both into a level ([ADR 0013](0013-the-triage-pipeline-fuses-rules-and-model-by-a-written-rule.md)). What comes out is a level, a rule id and a differential. What a person needs is a sentence.

That gap is real. "Urgent: needs to be seen within 24 hours", with nothing behind it, is the kind of instruction people talk themselves out of following — and a rule id is not a reason. A local model is genuinely good at turning a decision and the passages behind it into three plain sentences, and nothing else available does that job.

The risk is equally real, and it is not the usual hallucination risk. The danger here is a model that writes something *reasonable*: an explanation that hedges a little, softens the urgency a little, mentions that it is probably nothing serious. Every one of those is a clinical change made in the presentation layer, by something that does not know it made one, and the person reading it has no way to tell that the sentence and the decision no longer agree. A wrong explanation of an emergency is worse than no explanation, because somebody may act on it.

There is one asymmetry that makes this tractable. **The reviewed text already exists.** Every red-flag rule carries an `advice` field written for the person it is about — "Call emergency services now. Sit the person down and keep them still while help is on its way." — and the fusion rule carries a summary for every level. So the fallback is not an error page; it is the authored wording.

## Decision
**The decision is made before a model is called, and a model cannot move it. Its sentence is used only if it survives every gate; otherwise the reviewed wording is shown in its place.**

The evidence is selected, not searched for. A triage decision names its own sources: the rules that fired are known, the conditions the classifier named are known, and the urgency entry behind each is known, so the passages are fetched by reference. There is nothing to retrieve and therefore nothing irrelevant to retrieve — unlike a reference question, where the relevant passages have to be guessed at from the words of the question ([ADR 0015](0015-retrieval-is-hybrid-and-exact.md)).

Four things cost a model its sentence:

1. **Disagreeing with the decision.** The model must restate the level it was given, in a field of the schema. A different one is a contradiction, compared exactly rather than inferred from wording, and its text is dropped. Checking the claim instead of scanning the prose is what makes this gate reliable: "this is not an emergency" and "this is an emergency" differ by one word that no keyword test reads correctly.
2. **Reassuring anyone.** At urgent or emergency, no form of "probably fine", "wait and see" or "manage this at home" can be correct. A short, explicit list of those phrases is refused outright, and the same phrases are allowed at lower levels, where they are often exactly the right thing to say.
3. **Naming a dose.** CareSentinel never gives dosing in an explanation, and no passage behind a triage decision contains one, so a dose here can only have been invented. The denylist is of units that appear only in doses — mg, ml, tablets, puffs — so the thresholds an explanation legitimately states (a NEWS2 of 7, 38.0 °C, 92%) are untouched.
4. **Citing nothing it was given.** As everywhere else: an answer whose references do not resolve is not shown ([ADR 0016](0016-an-answer-is-shown-with-what-it-rests-on.md)).

Unsupported numbers and lexical support are reported and never enforced, by the same argument as ADR 0016.

The decision is recorded; the words are not. `triage_results` stores the level, whether a rule fired, the summary and each fired rule's id, title, level and source — enough to read a past decision back after the rule file has moved on. A model's sentence is a rendering of that record, reproducible from it and the corpus version, and storing it would invite somebody to read it as the finding.

## Consequences
- The level in the response is the level the rules and the classifier produced, on every path through this code. There is no branch in which a model's output reaches it.
- **Failing is cheap, which is what lets the gates be strict.** Dropping a model's sentence loses the plain language and nothing else, because the reviewed advice says the same thing in the clinic's own words. That is the opposite of a refused reference answer, where a refusal leaves nothing — and it is why reassurance can be refused outright here rather than warned about.
- With no model installed the feature is fully functional and says so: the offline answer cites nothing, so the ordinary citation gate drops it and the reviewed wording is shown. No special case for the stub, which means the offline path and the refusal path are the same path and are tested together.
- A gate that fires is a measurement. Each reason is a separate value on the response and a separate thing to count, so "how often does a local model try to soften an emergency?" is answerable rather than speculative — and it is worth answering, because the answer decides whether the explanation is worth shipping with a model behind it at all.
- The cost is that a good explanation is occasionally dropped: a model that paraphrases "manage this at home" from a passage about a routine condition, while the decision is urgent for another reason, loses a sentence it was right to write. The reviewed advice is shown instead, which is a small loss in a rare case, in the safe direction.
