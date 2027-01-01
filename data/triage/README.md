# Red-flag triage rules

`red-flags.yaml` holds the deterministic rules that run before any statistical model in
CareSentinel's triage pipeline. A rule that fires raises the urgency of a presentation. No rule
can lower it, and no model can overrule one.

**Teaching material.** Every rule names a public source, but the thresholds are simplified for a
student project and no clinician has reviewed them. They are not safe to care for a real patient
with. The file states this in its own `notice`, which the API returns alongside any result.

| | |
|---|---|
| Version | `2026.12` |
| Rules | 47 (31 emergency, 16 urgent) |
| Vocabulary | 61 symptoms, 10 yes/no facts, 12 measurements |
| Sources | 17, mostly NICE guidelines and the Royal College of Physicians' NEWS2 chart |
| Parsed by | [`app/services/triage_rules.py`](../../apps/api/app/services/triage_rules.py) |
| Evaluated by | [`app/services/triage.py`](../../apps/api/app/services/triage.py) |

The file is validated when the API starts. A broken rule stops the application rather than
quietly switching a safety control off; see
[ADR 0012](../../docs/adr/0012-red-flag-rules-run-before-any-model.md).

## Shape of the file

```yaml
version: "2026.12"
notice: "..."           # shown to anyone who sees a result from these rules
sources: [...]          # id, title, publisher, optional https url
observations: [...]     # name, label, unit, min, max  (min/max = the plausible range),
                        #   optional self_reported
facts: [...]            # name, label, question        (yes/no, about the person)
symptoms: [...]         # name, label, question, optional dataset_column
rules: [...]
```

A rule:

```yaml
- id: rf-stroke-fast
  title: "Possible stroke (FAST positive)"
  level: emergency          # emergency or urgent only
  category: neurological
  source: nice-ng128
  rationale: >-
    Why this pattern matters, in a sentence a clinician can agree or disagree with.
  advice: "What the person should do now."
  when:
    all:
      - fact: sudden_onset
      - any_symptom: [face_droop, weakness_of_one_body_side, slurred_speech]
```

### The `when` expression

Exactly one key per node:

| Node | Meaning |
|---|---|
| `symptom: name` | the person has that symptom |
| `any_symptom: [a, b, …]` | shorthand for `any` over two or more symptoms |
| `fact: name` | the yes/no fact is true |
| `observation: name` with `at_least:` and/or `at_most:` | the measurement is within those bounds |
| `all: [...]` | every part holds (two or more parts) |
| `any: [...]` | at least one part holds (two or more parts) |
| `not: {...}` | the part does not hold |

### What the loader rejects

- a rule id that does not start with `rf-`, or is used twice;
- a level other than `emergency` or `urgent`;
- a missing title, category, rationale, advice, `when`, or a source that is not declared;
- a symptom, fact or measurement a rule reads but the vocabulary does not declare — **and** one
  the vocabulary declares that no rule reads;
- a threshold outside the measurement's own plausible range, which catches unit mistakes such as
  a temperature of 100;
- a malformed condition: no key, two keys, an `any_symptom` with one entry, an `observation`
  with neither bound.

A condition that fails to parse is built as something that can never be true, so a file that
somehow got past validation still cannot make a rule fire by accident.

## Unknown is not absent

Conditions are evaluated in three-valued logic. A condition about something nobody has asked
about is **unknown**, never false.

| | `all` | `any` | `not` |
|---|---|---|---|
| any part false | false | continue | — |
| any part true | continue | true | — |
| otherwise, any part unknown | unknown | unknown | unknown |

So a rule has three outcomes, and the engine reports all three:

- **fired** — the rule is true. The highest level among the fired rules is the result.
- **undecided** — the rule is unknown *and* an answer could still raise the level. The engine
  lists the questions that would settle it, most urgent first, preferring the ones that would
  settle a rule already part-way matched. That list is what the symptom interview asks next.
- **not engaged** — the rule is false, or nothing in it matches at all.

A symptom history is only treated as closed (anything not written down is absent) when the
caller says so with `history_is_complete`. A free-text complaint and a clinic record both leave
it open.

## Measurements

`min` and `max` are the plausible range for a recording, not a normal range. A value outside it
is treated as a recording error: it is dropped, which leaves the rules that need it *undecided*
rather than letting a mistyped `9%` saturation fire an emergency, or a mistyped reading silence
one. Dropped values are reported back in `ignored_observations`.

`self_reported: true` marks an observation a person can answer about themselves without
equipment: their age, how many weeks pregnant they are, how long something has been going on.
Everything else needs a cuff, a thermometer, an oximeter or a glucose meter, so the symptom
interview only asks a patient for the ones marked this way, and reports the rest as questions it
could not ask. It defaults to **false**, which is the safe direction: an observation added here
without a decision is never put to a patient, and a remembered or guessed vital sign is worse for
the rules than a missing one.

`news2_score` is taken from the record as it was computed at the time (see
[`app/services/news2.py`](../../apps/api/app/services/news2.py)), never recomputed, so changing
the chart cannot rewrite a past triage.

## Vocabulary shared with the baseline dataset

Where a symptom also appears in the public symptom-disease dataset, `dataset_column` names the
column. It is the only tie between the two vocabularies, and the symptom interview reads a
complaint into both of them at once: a name declared here can be *asked about*, because the
question above it was reviewed, while a dataset column no rule mentions is *recorded and never
asked*, since no rule is waiting on the answer. A test asserts every such column really exists in `Training.csv`, so the rules and the
baseline model cannot drift into two different vocabularies. Symptoms with no
`dataset_column` are red-flag questions the dataset never asks, such as a non-blanching rash.

## Changing the rules

1. Edit the YAML. Keep the rationale honest: it is what a reviewer argues with.
2. Bump `version` — results record the version that produced them.
3. Run `pytest tests/test_triage.py`. The suite checks the shipped file, that every rule can be
   satisfied by its own conditions, and the clinical scenarios.
4. Add a scenario test for the new rule, including one that shows it does **not** fire.

## Sources

The rules draw on publicly available guidance, named in the file:

- Royal College of Physicians, *National Early Warning Score (NEWS) 2* (2017) — the early-warning
  thresholds and the single-parameter limits.
- NICE guidelines NG51 (sepsis), NG128 (stroke), NG143 (fever in under 5s), NG232 (head injury),
  CG151 (neutropenic sepsis), NG12 (suspected cancer), NG133 (hypertension in pregnancy),
  NG136 (hypertension), NG158 (venous thromboembolism), NG185 (acute coronary syndromes),
  NG225 (self-harm), NG111 (acute pyelonephritis).
- Resuscitation Council UK, *Emergency treatment of anaphylaxis*.
- Joint British Diabetes Societies, *The management of diabetic ketoacidosis in adults*.
- British Society for Rheumatology, *Diagnosis and treatment of giant cell arteritis*.

Where no single guideline covers a red flag, the rule cites `general-emergency-practice` and
says so rather than borrowing authority it does not have. Thresholds were not copied verbatim
from any of these documents; check each one before taking a number from this file for any other
purpose.
