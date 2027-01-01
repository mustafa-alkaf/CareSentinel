# Model card

CareSentinel contains four things that could be called a model, and they have very different
standing. This card covers all four, because describing only the classifier would misrepresent
what actually decides anything — and since the knowledge base was built, the classifier decides
nothing a person is told.

| | What it is | Decides what | Status |
|---|---|---|---|
| **Red-flag rules** | 47 deterministic rules over 61 symptoms, each citing a public source | The **floor** under every urgency | The thing that actually makes triage safe |
| **Condition knowledge base** | A naive-Bayes ranking over 90 conditions and 1,164 findings, combined from three public sources | **What the public assessment answers**, or that it cannot | Built, wired in, and measured on held-out patients ([E6](e6-conditions.md)) |
| **Symptom classifier** | Logistic regression + isotonic calibration over 132 binary symptoms, 41 conditions | Nothing any more. Kept as the measured baseline | Trained, evaluated, and superseded |
| **Local language model** | Llama 3.1 8B via Ollama, through one gateway | Wording, extraction and summarising — never a decision | Implemented; **never run on a real model** on this machine |

**None of it is a medical device, and none of it has been reviewed by a clinician.** It is a
student project. Every one of these numbers was measured on invented or synthetic data.

---

## 1. The red-flag rules

Not a statistical model, and the most important component. 47 rules
([`data/triage/red-flags.yaml`](../data/triage/red-flags.yaml)), each naming one of 17 public
sources, running **before** any model. A rule that fires raises urgency; **no rule can lower it and
no model can overrule one.**

On the 41 vignettes of E1, the rules alone catch **every emergency (recall 1.00)** while getting
the exact band right only 68% of the time. That is the right shape for a safety net: it would
rather send a routine case to an emergency than miss one.

The thresholds are simplified for a student project and no clinician has reviewed them. The file
says so in its own `notice` field, and the API returns that notice with the triage decision, so the
caveat travels with the answer.

---

## 2. The symptom classifier

**`logistic_regression-isotonic-cc00c869-s20`** — scikit-learn 1.5.1, 132 binary features, 41
classes, trained by `scripts/train_symptom_model.py` (`make train`).

### Intended use

To produce a **ranked differential** of up to 41 conditions from reported symptoms, as one input to
a triage pipeline whose floor is set by the rules, and as the shortlist a clinician or patient
reads. Full write-up: [docs/symptom-model.md](symptom-model.md).

### Out of scope

Diagnosis. Deciding urgency on its own — E1 measures exactly what that costs, below. Any patient
outside its 41 conditions, which it cannot say it has not seen. Any real clinical setting.

### Training data

[`data/symptom-disease`](../data/symptom-disease/), SHA-256 `cc00c869…`: 4,920 rows holding **304
distinct symptom profiles**, 132 symptom columns, 41 conditions, 5–10 profiles per condition. One
feature (`fluid_overload`) is dead — it is never set in any row. See
[docs/data-card.md](data-card.md) for what is wrong with this dataset and what its licence is.

### How it was evaluated

Repeated stratified k-fold — **5 folds × 5 repeats, seed 20 — over distinct symptom profiles, not
over rows.** This is the single most consequential choice in the whole model. The published split
is taken over rows, so copies of the same profile land on both sides of it and the test set is
largely made of profiles the model has already seen.

Because the clean task is saturated (several models score 1.000), models are selected under
**degraded symptom reporting** instead: the training side is never perturbed, and the held-out side
is degraded to imitate how people actually report symptoms.

| Scenario | What it does to the held-out profile |
|---|---|
| `clean` | Nothing |
| `forgets_some` | Each reported symptom forgotten with p = 0.3 |
| `forgets_half` | Each forgotten with p = 0.5 |
| `volunteers_extra` | Two unrelated symptoms added |
| `realistic` | Forgets 30% **and** volunteers two unrelated symptoms |
| `noisy` | Forgets half **and** volunteers three |

### Results

Top-1 accuracy, mean over 25 folds:

| Model | clean | realistic | noisy |
|---|---:|---:|---:|
| **logistic regression** | **1.000** | **0.934** | **0.737** |
| random forest | 1.000 | 0.901 | 0.701 |
| linear SVC *(the original project's model)* | 1.000 | 0.877 | 0.592 |
| Bernoulli naive Bayes | 0.978 | 0.854 | 0.659 |
| decision tree | 0.609 | 0.361 | 0.248 |

Every model is perfect or near-perfect on the clean task and they separate by up to 37 points once
the symptoms are degraded, which is the argument for measuring it that way.

### The calibration trade-off, which cost accuracy on purpose

The selected model's probabilities were badly calibrated, so sigmoid and isotonic calibration were
measured. Under `realistic`:

| Calibration | Top-1 | ECE | Brier |
|---|---:|---:|---:|
| none | **0.934** | 0.509 | 0.401 |
| sigmoid | 0.919 | 0.586 | 0.496 |
| **isotonic** *(selected)* | 0.863 | **0.058** | **0.216** |

**Isotonic calibration was chosen even though it costs 7 points of top-1 accuracy**, because an
expected calibration error of 0.51 means a confidence figure that is not merely imprecise but
misleading — "87%" next to an answer that is right about a third of the time. The probability is
shown to a person and feeds an abstention threshold, so being wrong about confidence is worse than
being wrong slightly more often. An uncalibrated model with a better headline number would have
looked better in a table and been worse to use.

Top-3 accuracy stays high throughout (0.99 under `realistic`, 0.91 under `noisy`), which is the
case for showing a shortlist rather than an answer.

### Where it fails

- **It cannot say "I have not seen this".** Every input gets one of 41 conditions. The rules and
  the abstention threshold exist because of this, not beside it.
- **Degradation hurts it in the direction that matters.** `noisy` is 0.737, and a patient who
  reports badly is often a patient who is unwell.
- **Five to ten examples per class.** Some conditions are described by a handful of profiles.
- **Synthetic data.** Nothing here transfers to a real clinic, and the 1.000 on the clean task is
  evidence about the dataset, not about the model.

---

## 3. The condition knowledge base

**What answers the public symptom assessment.** Built by `scripts/build_condition_kb.py`
(`make conditions`) from three public sources, combined through a hand-written crosswalk onto one
vocabulary of 61 canonical findings: 90 conditions, 1,164 condition-finding likelihoods. The data
and what each source can and cannot tell you are documented in
[data/conditions/README.md](../data/conditions/README.md) and
[docs/data-card.md](data-card.md).

### Why it exists

The classifier answered **AIDS** for a single reported fever, and **Dimorphic hemorrhoids** for no
symptoms at all. That is not a tuning problem. A discriminative model over 304 idealised profiles
has no way to represent "these findings are consistent with most of medicine"; asked for one of 41
labels it returns one, and with almost no features set it falls back to its intercepts. The fix was
not a better classifier but a different question: rank with explicit priors and per-condition
likelihoods, and let the answer be *"not enough information"*.

### What it does

Given canonical findings, it computes a log-space naive-Bayes posterior over the 90 conditions,
using prevalence priors normalised within each source. It then measures the Jensen-Shannon
divergence between the priors and the posterior: if the findings barely moved the distribution, or
fewer than two were given, it reports **not enough information** and names the findings that would
separate the leaders fastest, chosen by greedy information gain.

Every candidate it returns carries the findings that argued for it and the sources the condition is
known from, so a rank is never a bare number.

### How it was evaluated

[E6](e6-conditions.md) ranked DDXPlus's held-out patients and scored the result. It replaced three
hand-set claims with measurements, and contradicted one piece of the code:

| | Before E6 | After E6 |
|---|---|---|
| Refusing on one finding | a judgement call | answering there is wrong at rank 1 **51.1%** of the time |
| `MINIMUM_FINDINGS = 2` | chosen by hand | the score crosses zero **exactly there** under top-3 |
| `MINIMUM_DIVERGENCE = 0.02` | "a number a usability study should argue with" | **never fires**; an untested guard, now labelled as one |
| The likelihood floors | hand-set | a 27-setting sweep moves the error by **one point**; defaults kept |

On the **134,529-patient held-out test split**, given a patient's full recorded interview it
reaches top-1 **0.955** and top-3 **0.993**. Given three findings — closer to how a person uses
it — top-1 is **0.747** and top-3 **0.924**; given two, **0.585** and **0.813**.

**Read those numbers with the caveat attached.** DDXPlus supplied this knowledge base's priors and
most of its likelihoods, so its held-out split measures self-consistency rather than external
validity, on synthetic patients from a rule-based simulator. And the 41 conditions that came from
the profile-based source — every condition in the app that has educational guidance attached —
have **no patients in DDXPlus at all**, so none of these figures describe them.

### What it is not

Not trained, and not validated on anybody real. `UNLISTED_LIKELIHOOD_PROFILES`, the floor governing
those 41 conditions, **cannot be measured by E6** and remains hand-set. No clinician has reviewed
the crosswalk, whose own file records `"reviewed_by": "nobody"`.

### Where it fails, known today

- `urinary_symptoms, fever` does not rank urinary tract infection first — the source entry for UTI
  lists urinary symptoms and does not mention fever.
- `headache, fever, stiff_neck` returns no meningitis, because **no source in the combination
  contains it**. A condition nothing describes cannot be ranked however likely it is.
- Tuberculosis sometimes outranks pneumonia on a chest picture, a prior artefact of DDXPlus's
  case mix rather than anything about the patient.
- Educational guidance exists for only the 41 catalogue conditions, so ranking one of the other 49
  gives a differential with no advice attached. The app says so rather than showing empty tabs.

---

## 4. What E1 actually showed about triage

The 41 vignettes, written in the style of Semigran et al. (BMJ 2015):
4 routine, 9 soon, 13 urgent, 15 emergency. The measure that matters is **under-triage** — sending
somebody home who needed to be seen.

| Arm | Exact band | **Under-triage** | Over-triage | Emergency recall | Critical under-triage |
|---|---:|---:|---:|---:|---:|
| Baseline SVC alone | 0.634 | 0.268 | 0.098 | 0.533 | 0.133 |
| Retrained model alone | 0.610 | **0.341** | 0.049 | 0.400 | **0.333** |
| Rules alone | 0.683 | 0.268 | 0.049 | **1.000** | **0.000** |
| **Rules + model (shipped)** | **0.902** | **0.000** | 0.098 | **1.000** | **0.000** |
| Rules + model + safety net | 0.659 | 0.000 | 0.341 | 1.000 | 0.000 |

Three things to read here, and only one of them is good news:

1. **The hybrid under-triages none of the 41**, where either component alone misses 27–34% and
   either model alone misses between a third and a half of the emergencies.
2. **The better classifier is the worse triager.** The retrained model beats the baseline on every
   diagnostic measure and under-triages *more* (0.341 vs 0.268), missing a third of the critical
   cases against the baseline's eighth. Diagnostic accuracy and triage safety are not the same
   quantity, and improving the first does not improve the second.
3. **The extra safety net was rejected.** Putting a floor under any unanswered emergency rule kept
   under-triage at zero and pushed over-triage from 0.098 to 0.341 — a third of all patients sent
   to an emergency department. It is recorded as a measured arm rather than quietly dropped.

On diagnosis, over the 29 vignettes whose condition the dataset can express at all: the retrained
model gets top-1 0.759 and **top-3 0.862**, against the baseline's top-1 0.759 and top-3 0.759 —
the retrained model's gain is in the shortlist, which is how it is used. Both miss the same four:
anaphylaxis, upper GI bleed, ketoacidosis and hypoglycaemia, **none of which the dataset contains**.
Those four are caught by the rules, which is the division of labour working as designed.

Recorded run: [docs/experiments/e1-triage.json](experiments/e1-triage.json). Write-up:
[docs/e1-triage.md](e1-triage.md).

---

## 5. The local language model

Llama 3.1 8B and `nomic-embed-text` via Ollama, on the machine, behind one gateway
([docs/ai-assistant.md](ai-assistant.md)).

### What it is allowed to do

Extract symptoms from free text, word a question the **rules** chose, summarise record rows that
are named beside the summary, draft a note from a consultation, and answer a clinical question from
retrieved passages **with its citations or not at all**.

### What it is not allowed to do

Decide anything. It does not choose an interview question, set an urgency, make a diagnosis, or
write a prescription. An explanation that disagrees with the decision it is explaining is thrown
away ([ADR 0018](adr/0018-an-explanation-cannot-change-the-decision-it-explains.md)).

### Status, stated plainly

**No language model has ever run on this machine.** Ollama is not installed. Every AI code path is
exercised against a deterministic stub, and with no model installed `LLM_BACKEND=auto` falls back
to reviewed wording and says so on screen. Therefore:

- The E1 language-model arms (c, d) have **not been run**.
- The E2 grounding half is **the offline template, not a model**; the recorded run says so in its
  own `grounding_is_not_a_model` field. Its retrieval half is a real result.
- The tokens-per-second figure E4 was meant to report **does not exist**.

These are gaps, not results. They need `ollama pull llama3.1:8b && ollama pull nomic-embed-text`,
then `make knowledge` and `make ground`.

### Known risks, unmitigated

- **Fabrication.** Mitigated by refusing an answer without citations, not eliminated; a model can
  still misread a passage it cites.
- **Automation bias.** A summary at the top of a record is read as fact. Every assistant output
  names the rows it rests on, and E5's task D3 exists to test whether anybody opens them.
- **Identifiers in prompts.** Calls are logged with identifiers removed; the prompt itself is
  constructed from record data, which is the point and also the exposure. Nothing leaves the
  machine, because the model runs on it.

---

## Maintenance

Retraining is `make train`, which rewrites [`docs/experiments/symptom-model.json`](experiments/symptom-model.json)
with the dataset's SHA-256, the artifact's SHA-256, the seed, and the full protocol, so any figure
in a write-up can be traced to the bytes that produced it. The model artifact is a build artifact:
it is never committed, the Docker image trains it at build time, and the tests train their own copy.

`scripts/check_baseline_predictions.py` (`make baseline`) holds the original project's model to its
published predictions, so the thing the research is compared against cannot drift silently.

CI retrains on every push with one repeat instead of five, to check the pipeline still runs. It does
not assert these numbers: scikit-learn does not promise bit-identical fits across platforms and BLAS
builds.
