# 0016: An answer is shown with what it rests on, or it is not shown

**Status:** Accepted (Phase 3)

## Context
A language model asked a clinical question will answer it. That is the problem, not the feature. It will answer a question the reference data does not cover, it will cite a source that does not exist, and it will state a dose it was never given — all in the same confident register as an answer that is correct, and all in a context where a clinician reading between patients has no way to tell the difference.

The usual answer to this is "retrieval-augmented generation": put the sources in the prompt and ask the model to use them. That is necessary and nowhere near sufficient. Nothing about putting passages in a prompt makes a model use them, cite them accurately, or stop at their edges. If the system cannot check those three things afterwards, it has added a citation-shaped decoration to an unverifiable answer, which is worse than no citation at all, because a citation is read as a promise.

CareSentinel's corpus makes checking possible in a way a scraped corpus does not. Every passage has a stable reference (`drug:ciprofloxacin`), names the file and version it came from, and is short enough to read. So a citation is not a gesture at a document: it resolves, or it does not.

## Decision
**An answer is returned with the passages it cites, or it is not returned.** Four gates, in order, each refusing rather than softening:

1. **Retrieval.** No passage above the relevance floor means no model call at all. A question the corpus does not cover is refused by the retriever, before a model has the chance to write something plausible about it. This is also the cheapest guardrail in the system: it costs nothing and it is the only one that cannot be talked around.
2. **Shape.** The answer must validate against `GroundedAnswer` — the answer, whether the passages contained it, and the references used. The schema constrains decoding and the gateway repairs once ([ADR 0014](0014-every-model-call-goes-through-one-gateway.md)).
3. **Citations.** Every reference must be one the model was actually given. An invented one is dropped; an answer whose citations were *all* invented, or which cited nothing, is refused and its text is never shown. There is nothing to check it against, so there is nothing worth showing.
4. **Numbers.** Every number in the answer is checked against the cited passages. A dose, a threshold or a reference range that appears in no passage is flagged by value, in the warning text, where a clinician will read it.

Two measures are **reported and never enforced**:

- **Unsupported numbers** warn rather than refuse. A model restating "three cautions" should not be refused for the absence of a digit, and small counting numbers are ignored for that reason.
- **Lexical support** — the share of the answer's own words (excluding the question's) that appear in its cited passages — is reported on every answer. It measures how *checkable* an answer is, not whether it is right: a faithful paraphrase scores lower than a useless copy. Enforcing it would refuse good answers and reward quotation.

Refusals carry the passages too. A refusal without them would throw away the reference entries the question did match, which are often exactly what the clinician wanted.

## Consequences
- The assistant can say "the reference data does not cover this", and that answer is a first-class outcome with its own reason code rather than a failure. Four reasons are distinguished — not in the corpus, not in the passages, unsupported, model failed — because they are four different things to tell a clinician and four different things to count in an experiment.
- Every answer carries a measurement of its own verifiability. E2 reports these distributions, so "the guardrails work" becomes a number per reason rather than an assertion.
- A model that behaves well pays nothing for the gates; one that invents is caught by construction rather than by review. The cost is that an answer built on a legitimate synonym scores as weakly supported and is flagged — a false alarm, and the acceptable direction for one.
- With no model installed the feature degrades rather than disappears: retrieval still works, so the closest reference entry is returned, quoted, cited, and labelled as a quotation that was matched to the question rather than read against it. That label is in the answer text itself, so it survives being copied somewhere else.
- None of this claims the answer is *true*. It claims the answer cites passages that exist, says nothing numerically that those passages do not, and is shown beside them. A clinician still has to read it, and the interface is built to make that the easy thing to do.
