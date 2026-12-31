# E1: triage over clinical vignettes

The experiment behind **RQ1**, at the end of Phase 2 — before any language model is involved. It
asks a narrower question than RQ1 finally will: *given the same presentations, how do a classifier,
a rule engine, and the two together compare on urgency, and in particular on the error that
harms people?*

```bash
cd apps/api && python -m scripts.train_symptom_model   # or: make train
cd apps/api && python -m scripts.evaluate_triage       # or: make evaluate
```

The recorded result is [experiments/e1-triage.json](experiments/e1-triage.json), which includes
every arm's answer to every vignette.

## The vignettes

41 cases in [data/vignettes/vignettes.yaml](../data/vignettes/vignettes.yaml): 15 emergency, 13
urgent, 9 needing an appointment within days, 4 routine. Each has a narrative, an age, the
symptoms present, the symptoms explicitly **denied**, yes/no facts, measurements, a reference
urgency and a one-line rationale.

They are **CareSentinel's own**, written from the presentations the red-flag rules cite and from
common primary-care complaints. They are *not* the published symptom-checker vignette sets
(Semigran et al., *BMJ* 2015, and its successors): those are other people's work, and reproducing
them from memory would be both wrong and worthless as a benchmark. Obtaining them properly is
future work, and until then **these numbers are not comparable with published symptom-checker
results** — only the arms are comparable with each other.

Two deliberate properties:

- **Denials are part of the case.** The reflux vignette is chest pain with every cardiac feature
  ruled out; the lower-urinary-tract vignette is the kidney-infection vignette with the fever and
  the loin pain ruled out. A system that cannot represent "asked and absent" cannot tell those
  pairs apart, and a one-hot symptom vector cannot.
- **Only 29 of 41 have a diagnosis the dataset can express.** The 41-condition dataset has no
  label for meningitis, sepsis, subarachnoid haemorrhage, pre-eclampsia, anaphylaxis in an infant,
  or suicidal intent. Most of the emergencies are outside its vocabulary entirely.

## The arms

Five configurations of one pipeline, not five pipelines
([triage_pipeline.py](../apps/api/app/services/triage_pipeline.py)):

| Arm | What it is |
|---|---|
| `baseline` | the published linear SVC alone, its single condition mapped to that condition's urgency |
| `model` | the retrained model alone, its differential mapped the same way |
| `rules` | the red-flag rules alone; anything they do not catch falls through to routine |
| `hybrid` | rules first, then the retrained model |
| `hybrid+safety_net` | the hybrid, with an **unanswered** emergency rule putting a floor of *urgent* under the answer |

Mapping a condition to an urgency needs
[data/triage/condition-urgency.yaml](../data/triage/condition-urgency.yaml): a classifier returns
a condition and never an urgency, so without that mapping it cannot be compared with a triage
system at all. That file is itself a finding — the gap between "what is it" and "how soon".

## Results

| Arm | exact | under-triage | over-triage | emergency recall | **critical under-triage** | mean bands |
|---|---|---|---|---|---|---|
| `baseline` | 0.634 | 0.268 | 0.098 | 0.533 | 0.133 | 0.44 |
| `model` | 0.610 | 0.341 | 0.049 | 0.400 | 0.333 | 0.51 |
| `rules` | 0.683 | 0.268 | 0.049 | **1.000** | **0.000** | 0.39 |
| **`hybrid`** | **0.902** | **0.000** | 0.098 | **1.000** | **0.000** | **0.10** |
| `hybrid+safety_net` | 0.659 | 0.000 | 0.341 | 1.000 | 0.000 | 0.44 |

*Critical under-triage* is an emergency answered as routine or as "in the next few days" — the
error that harms people. *Emergency recall* is the share of emergencies answered as emergencies.

### What it shows

**1. A classifier alone is unsafe at triage, however good its diagnosis.** The baseline misses 47%
of emergencies and the retrained model 60%. The retrained model is the *better diagnoser* (top-3
0.862 against the baseline's 0.759) and the *worse triager*, because its calibration makes it
abstain more often, and an abstention lands at "in the next few days". Accuracy on a condition
label and safety on urgency are not the same quantity, and optimising the first does not buy the
second.

**2. The rules alone miss no emergency and are not a triage system.** Emergency recall 1.000 and
zero critical under-triage, but they under-triage 27% of cases: a red flag only escalates, so
everything it does not catch falls through to routine. They are a filter, not an answer.

**3. Together they are both safe and useful.** Zero under-triage of any kind, 90% exact agreement
with the reference, and a mean error of 0.10 bands, for 9.8% over-triage — four cases sent more
urgently than needed. That is the RQ1 shape: near-zero under-triage at a stated over-triage cost.

**4. Safety-netting on unanswered rules bought nothing here, and cost a lot.** Under-triage was
already zero, so the floor could only raise cases that did not need raising: over-triage went from
0.098 to 0.341 and exact agreement fell from 0.902 to 0.659. It is kept as a measured arm, and
turned off by default. On a population with more missing information — a free-text complaint
rather than a written vignette — the trade-off could invert, which is why the arm exists.

### Diagnosis, where the dataset can express it

| Ranker | top-1 | top-3 | n |
|---|---|---|---|
| `baseline` | 0.759 | 0.759 | 29 |
| `model` | 0.759 | **0.862** | 29 |

Equal at top-1. The baseline's top-3 equals its top-1 because it has no top-3: `SVC` returns one
class, always, with no probability and no alternative. This is measured **per ranker, not per
arm**: an arm whose rules answer first never asks the model, so scoring diagnosis per arm would
measure how often each arm consulted its model rather than how good that model is.

## Threats to validity

- **The vignettes are the author's and favour the rules.** They were written from the presentations
  the rules cite, so the rules are being examined on their own syllabus. The honest reading of "zero
  under-triage" is *the rules cover the emergencies they were written for*; whether they cover the
  ones nobody wrote a rule for is exactly what an independent vignette set would answer.
- **The reference levels are one person's judgement**, not a clinician's, and not a consensus of
  several.
- **41 cases is small.** One case is 2.4 percentage points, and the confidence interval around 0.000
  under-triage still includes several percent.
- **Written vignettes are complete in a way patients are not.** A vignette states the facts the
  rules need; a real patient has to be asked. The symptom interview in Phase 3 is where that gap
  gets measured, and `hybrid+safety_net` exists for it.
- **The urgency map is a simplification.** "How soon should someone with pneumonia be seen" has no
  single answer; the severe-asthma vignette is in the set precisely to show that a condition label
  cannot carry severity.

## Next

- Obtain and add a published vignette set with its licence terms, and re-run every arm on it.
- Have a clinician review both the reference levels and the rules.
- Add the Phase 3 arms: the grounded local model, and the model with mandatory citations, against
  the same vignettes and the same metrics.
