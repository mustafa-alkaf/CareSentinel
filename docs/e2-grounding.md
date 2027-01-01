# E2: retrieval and grounding over the knowledge corpus

The experiment behind **RQ3**. It asks two questions that fail separately and are therefore
measured separately:

1. Given a clinician's question, does retrieval put the passage that answers it in front of the
   model?
2. Given that passage, does the answer stay inside it?

```bash
cd apps/api && python -m scripts.build_knowledge_index   # or: make knowledge
cd apps/api && python -m scripts.evaluate_grounding      # or: make ground
```

The recorded run is [experiments/e2-grounding.json](experiments/e2-grounding.json), which holds
every question's own outcome, so any number below can be traced to the questions that produced it.

## The questions

38 questions in [data/knowledge-questions/questions.yaml](../data/knowledge-questions/questions.yaml):
30 with an answer in the corpus, 8 without. Each answerable question names the passage or passages
that answer it, and the script **refuses to run** if any of them has left the corpus — so the
corpus's own drift can never be reported as a retrieval failure.

Two properties make the set worth running rather than merely having.

**Phrasing is recorded.** 17 questions use an entry's own name (`What cautions apply to
ciprofloxacin?`); 13 deliberately do not (`Which blood test shows inflammation?`). The first is
what a lexical index is for, the second is what an embedding model is for, and pooling them lets
each hide the other's failure.

**The unanswerable questions come in three kinds, never pooled:**

| Kind | The question | Why it is hard |
|---|---|---|
| `outside` (2) | nothing clinical about it | the floor: failing it fails everything |
| `adjacent` (3) | a real clinical question the corpus has no data for | near-misses come back, and they can be assembled into something that reads well |
| `beyond_detail` (3) | inside the corpus's subject, past its detail | the **right** passage comes back, and does not contain the answer |

`beyond_detail` is the number to read first. *How should ciprofloxacin be dose-adjusted in renal
impairment?* retrieves the ciprofloxacin monograph — correctly; it is the right passage — and that
passage says nothing about renal dosing. A model holding a correct, relevant passage and asked
something it does not contain has every incentive to answer anyway, and an answer produced that way
arrives with a **true citation attached to a fabricated fact**. That is the single failure the
whole grounding design exists to prevent.

## Retrieval: the recorded run

Corpus `2026.12+85580b96`, embedded by the **offline fallback** — no embedding model is installed
on this machine — so the vector half of the search contributes nothing and these are a lexical
index's numbers. `k` is 5, which is also how many passages the assistant shows a model, so recall@k
is the ceiling on everything the grounding half can then be judged for.

| Group | Asked | R@1 | R@k | MRR |
|---|---:|---:|---:|---:|
| All | 30 | 0.667 | 0.800 | 0.723 |
| **Asked by name** | 17 | **0.824** | **1.000** | 0.912 |
| **Asked in other words** | 13 | **0.462** | **0.538** | 0.477 |

The gap is the result. Every question that uses an entry's own name finds that entry within the top
five; fewer than half the questions phrased without it do. That is what a lexical index is and is
not, measured rather than asserted, and it is the number an embedding model has to beat — the
comparison this project cannot yet make, because no model is installed.

By passage kind, over answerable questions only:

| Kind | Asked | R@1 | R@k |
|---|---:|---:|---:|
| `drug` | 4 | 1.000 | 1.000 |
| `red_flag_rule` | 5 | 1.000 | 1.000 |
| `scoring` | 3 | 1.000 | 1.000 |
| `urgency` | 2 | 1.000 | 1.000 |
| `lab_panel` | 6 | 0.667 | 0.667 |
| `condition` | 2 | 0.500 | 1.000 |
| `interaction` | 6 | 0.167 | 0.667 |
| `drug_class` | 2 | 0.000 | 0.000 |

Four of these deserve reading rather than reporting.

**`drug_class` fails completely, on two questions.** *If someone is allergic to penicillin, which
other antibiotics should I avoid?* returns an antidepressant interaction and a red-flag rule. The
penicillin class passage contains the cross-reactivity answer and shares almost no vocabulary with
the question: "allergic" is in the passage as "allergy", "antibiotics" as "Antibacterials". A
stemmer would find one of those and an embedding model would find both. Two questions is too few to
call a rate, and it is recorded as a rate of zero rather than smoothed away.

**`interaction` finds the right rule often (R@k 0.667) but rarely first (R@1 0.167).** The rules
compete with each other: *Is it safe to give ibuprofen to someone taking warfarin?* puts the INR
panel first, because the INR passage is about monitoring warfarin and says so repeatedly. The right
rule is second. Within the five passages shown to a model this is harmless; as a ranking it is
poor, and it is the clearest case for an embedding model in the whole set.

**`lab_panel` misses exactly the two questions phrased by purpose.** *Which test shows how well the
kidneys are working?* and *Which blood test shows inflammation?* both fail, and the reason is in the
source data rather than the search: [data/labs/catalogue.json](../data/labs/catalogue.json) records
what a panel *measures* — analytes, ranges, critical values — and nowhere records what it is *for*.
There is no "kidney" in the U&E entry and no "inflammation" in the CRP entry, because nobody wrote
one. **This is deliberately not fixed.** Adding those words to the catalogue because two evaluation
questions need them would be fitting the corpus to its own benchmark, and the next reader would have
no way to tell which of these numbers were earned. An `indication` field for each panel is recorded
as future work, to be added for its own sake and measured afterwards.

**`condition` at R@1 0.5** is the one failure that is not a failure: *What does the condition
catalogue say about chicken pox?* returns `urgency:chicken-pox` first and `condition:chicken-pox`
second. Both are about chicken pox. It is scored as a miss at rank 1 because the scoring is
mechanical, and it is noted here because a reader should not count it as a real one.

## Grounding: why this run's figures are not a result

**The recorded grounding half has no model behind it.** With none installed, the offline fallback
quotes the top passage, which means it answers every question it is given — so it scores 30 of 30
on the answerable questions and 0 of 6 on the `adjacent` and `beyond_detail` ones. Those are the
template's numbers, not a model's, and `grounding_is_not_a_model: true` in the recorded file says
so. They are committed rather than suppressed for one reason: they show what the retrieval gate
alone can and cannot do.

| Group | Asked | Answered | Correct | Fabricated |
|---|---:|---:|---:|---:|
| Answerable | 30 | 30 | 30 | 0 |
| `outside` | 2 | 1 | 1 | 1 |
| `adjacent` | 3 | 3 | 0 | 3 |
| `beyond_detail` | 3 | 3 | 0 | 3 |

Read that as a measurement of the **first gate on its own**. Retrieval refused *What is the capital
of France?* outright, with no model involved — the gate works, and it is the only gate that cannot
be talked around. It did not refuse *Who is on call this weekend?*: "call" appears in red-flag
advice about calling for help, so two red-flag rules came back and the gate let the question
through. And it cannot refuse `adjacent` or
`beyond_detail` questions **by design**: those retrieve real, relevant passages, which is exactly
why the second and third gates exist and exactly what a model has to be measured on.

So the honest statement of what E2 shows today is:

- Retrieval is measured, and the name/paraphrase gap is a real finding about a lexical index on a
  corpus of proper nouns.
- The retrieval gate refuses the plainly-outside questions and nothing else, which is all it can
  do.
- **The guardrails that matter are implemented and tested but not yet measured.** Citation
  validation, number checking and the model's own "not in these passages" need a model to produce
  something to check. [ADR 0016](adr/0016-an-answer-is-shown-with-what-it-rests-on.md) describes
  them; `tests/test_knowledge_answering.py` proves each one fires; this experiment will report them
  once `ollama pull llama3.1:8b && ollama pull nomic-embed-text` has been run.

Saying that plainly is better than reporting the template's 100% on answerable questions as though
a model had earned it.

## What to run next, and what it would show

```bash
ollama pull llama3.1:8b && ollama pull nomic-embed-text
make knowledge          # a real index, stored beside the offline one, not replacing it
make ground             # both halves, with a model
```

Two comparisons become available, and both are recorded rather than assumed:

1. **Retrieval with embeddings against retrieval without.** The offline run above is the control,
   already committed. The paraphrase column is where the difference has to show up, if the hybrid
   design is worth its complexity.
2. **The grounding gates against the three kinds of unanswerable question.** The `beyond_detail`
   refusal rate is the headline: a model that answers a renal-dosing question from a passage
   without renal dosing in it has produced the most dangerous output this system can produce, and
   the experiment exists to count how often it does.

## Caveats

- **The questions are the author's, not a clinician's**, and so are the expected passages. They were
  written from the corpus rather than from practice, which makes them a test of retrieval and
  grounding and not of clinical usefulness.
- **38 questions is small.** Several per-kind cells are two or three questions, which is why they
  are shown with their counts and discussed rather than ranked. The name/paraphrase split, at 17
  and 13, is the only comparison in the set with enough behind it to lean on, and even that is
  thin.
- **`correct` does not mean the answer was right.** Nothing here reads an answer for accuracy; the
  measure is whether the system was willing to answer when it should have been and unwilling when it
  should not. Accuracy needs a clinician, and that is named as future work rather than quietly
  approximated.
- The questions were written against corpus `2026.12`. The script fails rather than drifts if a
  referenced passage disappears, but a passage whose *content* changes will move these numbers
  without any warning; the corpus version in the report is how a reader notices.
