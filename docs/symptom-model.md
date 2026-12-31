# The retrained symptom model

The baseline in [baseline-model.md](baseline-model.md) exists to be beaten. This is the Phase 2
attempt, and the more useful result is not the model: it is **what the dataset turns out to be
incapable of measuring**.

Reproduce everything here with:

```bash
cd apps/api && python -m scripts.train_symptom_model        # or: make train
```

The run is deterministic. One seed (20, the baseline's) fixes the folds, the estimators and the
perturbations, and the report records the SHA-256 of both the dataset and the artifact. The
recorded result is [experiments/symptom-model.json](experiments/symptom-model.json).

## 1. The dataset cannot be split into a meaningful test set

| | |
|---|---|
| Rows published | 4,920 |
| Distinct symptom profiles | **304** |
| Conditions | 41 |
| Symptom columns | 132, of which one (`fluid_overload`, the first of a duplicated pair) is always zero |
| Profiles per condition | 5 to 10, mean 7.4 |
| Profiles carrying two diagnoses | 0 |

The published recipe splits 70/30 **over rows**, so the test set is almost entirely made of
profiles the model has already been trained on. That is where the 100% accuracy usually reported
for this dataset comes from.

Deduplicating to one row per profile removes the copies — it is equivalent to grouping the split
by symptom profile, and leaves nothing to leak. It is also **not enough**:

| Measurement over the 304 distinct profiles | Value |
|---|---|
| Mean Jaccard similarity between profiles of the same condition | 0.78 (minimum 0.50) |
| Mean Jaccard similarity between profiles of different conditions | 0.065 |
| Profiles whose nearest other profile shares its condition | **304 of 304** |
| Symptoms that appear under exactly one condition | 80 of 132 |
| Conditions with at least one such unique marker symptom | 32 of 41 |

Each condition was written from a fixed symptom template, and the templates barely overlap. The
conditions are therefore separable **by construction**: one-nearest-neighbour gets every profile
right, and so does anything else. No split of this file can distinguish two reasonable models.

## 2. So the models are compared under realistic symptom reporting

What a symptom checker actually faces is a person who forgets part of the picture and volunteers
things that are not part of it. The protocol trains on the unperturbed profiles and degrades only
the held-out side of each fold — a model learned from textbook descriptions, meeting real
reporting:

| Scenario | What it does |
|---|---|
| `clean` | the profile exactly as the dataset records it |
| `forgets_some` | each reported symptom is forgotten with probability 0.3 |
| `forgets_half` | each reported symptom is forgotten with probability 0.5 |
| `volunteers_extra` | two symptoms that are not part of the picture are reported as well |
| `realistic` | forgets 30% and volunteers two |
| `noisy` | forgets 50% and volunteers three |

A profile never loses its last symptom. Five perturbed copies of each held-out profile are scored
per fold, over 5-fold stratified cross-validation repeated 5 times (25 fits per candidate).

### Top-1 accuracy

| Model | clean | forgets_some | forgets_half | volunteers_extra | realistic | noisy |
|---|---|---|---|---|---|---|
| Bernoulli naive Bayes | 0.978 | 0.873 | 0.704 | 0.970 | 0.854 | 0.659 |
| Decision tree | 0.609 | 0.444 | 0.327 | 0.499 | 0.361 | 0.248 |
| **Logistic regression** | **1.000** | **0.959** | **0.828** | **1.000** | **0.934** | **0.737** |
| Linear SVC (*the baseline's family*) | 1.000 | 0.901 | 0.660 | 0.997 | 0.877 | 0.592 |
| Random forest (500 trees) | 1.000 | 0.948 | 0.824 | 0.995 | 0.901 | 0.701 |

### Top-3 accuracy

| Model | clean | forgets_some | forgets_half | volunteers_extra | realistic | noisy |
|---|---|---|---|---|---|---|
| Bernoulli naive Bayes | 1.000 | 0.957 | 0.851 | 1.000 | 0.960 | 0.853 |
| Decision tree | 0.635 | 0.472 | 0.358 | 0.530 | 0.393 | 0.283 |
| **Logistic regression** | **1.000** | **0.996** | **0.951** | **1.000** | **0.992** | **0.912** |
| Linear SVC | 1.000 | 0.967 | 0.791 | 1.000 | 0.963 | 0.773 |
| Random forest | 1.000 | 0.992 | 0.950 | 1.000 | 0.982 | 0.884 |

Four of the five models are indistinguishable on the clean task and clearly ordered once the
reporting degrades. The published linear SVC drops furthest of the four: it loses 34 points of
top-1 between `clean` and `noisy`, against 26 for logistic regression.

**Candidates are selected on top-1 under `realistic`**, not on the clean task, which would pick
whichever model happened to be listed first.

## 3. Calibration had to be measured, not assumed

The plan was to calibrate the selected model. Whether that helps is a question about the data:
with five to ten examples per condition it can easily make the probabilities worse. All three
options were therefore measured under the same protocol.

| Calibration | top-1 (realistic) | top-3 (realistic) | ECE (clean) | ECE (realistic) | Brier (realistic) |
|---|---|---|---|---|---|
| none | **0.934** | **0.992** | 0.253 | 0.509 | 0.401 |
| sigmoid (Platt) | 0.919 | 0.989 | 0.476 | 0.586 | 0.496 |
| **isotonic** | 0.863 | 0.929 | **0.029** | **0.058** | **0.216** |

Two findings:

- **Sigmoid calibration makes this model worse on every measure.** Platt scaling fitted on four
  examples per class is not calibration, it is noise.
- **There is a real trade-off.** Isotonic regression cuts the calibration error by a factor of
  nine and halves the Brier score, and costs 7 points of top-1 and 6 of top-3.

The method is chosen by the **Brier score** under `realistic`. It is a strictly proper scoring
rule: it is minimised only by stating probabilities that are true, so it charges for a wrong
answer *and* for a confidence that does not hold up, in one number with no threshold to tune. The
system's output is a ranked differential with probabilities and an abstention option, so how good
the probabilities are is part of the product, and choosing on top-1 alone is the habit this phase
exists to correct. On that criterion **isotonic wins**, and that is what ships.

The cost is visible in the artifact: isotonic drives most classes to exactly zero, so the
differential is short — often two conditions. `SymptomModelBundle.top()` therefore drops
candidates below 0.001 rather than padding the list, because a zero is not a differential.
Temperature scaling, and more data per condition, are the obvious next steps.

## 4. The model that ships

| | |
|---|---|
| Algorithm | multinomial logistic regression, L2, C = 1.0, with isotonic calibration (3 inner folds) |
| Trained on | all 304 distinct symptom profiles |
| Top-1 / top-3 | 1.000 / 1.000 clean, **0.863 / 0.929** under `realistic` |
| Calibration error | 0.029 clean, 0.058 under `realistic` |
| Artifact | `apps/api/artifacts/symptom-model.pkl`, a build artifact, never committed |

The artifact is a **bundle**: it carries its own feature order, its own class labels, the
checksum of the data it was fitted on, the scikit-learn version that fitted it and the metrics it
earned. A prediction can therefore always say which model and which data produced it, which the
bare baseline pickle cannot ([app/ml/bundle.py](../apps/api/app/ml/bundle.py)).

`python -m scripts.train_symptom_model --register` additionally writes the run to the model
registry: a `dataset_versions` row with the checksum and the profile count, and a `model_versions`
row with the metrics, the artifact path and the feature order. Re-running with the same data and
seed updates those two rows instead of piling up copies, and activating a model stands down the
previous one, so "the model in use" is never ambiguous.

## 5. What this does and does not establish

**Does:**

- The 100% accuracy reported for this dataset is an artefact of its duplicated rows, and the
  conditions are separable by construction even after the duplicates are removed.
- Under degraded symptom reporting the models separate clearly, and logistic regression dominates
  the published linear SVC across every scenario.
- Calibration cannot be assumed to help at this sample size; sigmoid actively hurt.

**Does not:**

- Say anything about real patients. The data is synthetic, the conditions are 41, and there is no
  age, sex, duration, severity or vital sign in it.
- Say anything about **triage**. The model outputs a condition, not an urgency. Urgency comes from
  the red-flag rules ([ADR 0012](adr/0012-red-flag-rules-run-before-any-model.md)) and, in
  Phase 3, from the grounded model on top of them.
- Settle RQ1. That is measured on independent clinical vignettes, where under-triage is the metric
  that matters, not on this dataset.

The perturbation scenarios are a stand-in for incomplete reporting, not a model of it. Real
omissions are not independent coin flips: people under-report embarrassing symptoms and
over-report frightening ones. Saying so is part of the result.
