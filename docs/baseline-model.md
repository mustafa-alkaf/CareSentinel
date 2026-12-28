# Baseline symptom model

The symptom assessment feature, and the RQ1 experiments, start from a deliberately simple baseline: the approach most commonly published for the public symptom-disease dataset in [data/symptom-disease](../data/symptom-disease).

## How it is built

`python -m scripts.train_baseline` (or `make baseline`):

1. Reads `Training.csv`: 132 binary symptom columns and a `prognosis` label with 41 diseases.
2. Encodes labels as indices into the alphabetically sorted disease list.
3. Splits 70/30 with seed 20 and fits `sklearn.svm.SVC(kernel="linear")` on the 70%.
4. Writes `apps/api/artifacts/baseline-svc.pkl` atomically and prints its SHA-256.

The model is a build artifact. It is never committed: the Docker image trains it at build time, CI trains it before the reference checks, and the test suite trains its own copy. Training takes about a second. `python -m scripts.check_baseline_predictions` compares its output with the reference cases in `apps/api/tests/fixtures/baseline_prediction_cases.json`.

## How inference works

Input symptoms are trimmed, normalized for case, spacing, underscores and hyphens, de-duplicated in first-seen order, and matched against the model's feature names and their readable forms. Unknown terms are reported to the user, never silently corrected. Recognized symptoms set positions in a zeroed 132-value vector, and the SVC returns one class. No probability is produced, and none is invented.

Two dataset quirks are handled explicitly:

- The CSV header contains `fluid_overload` twice. pandas renames the second to `fluid_overload.1`, and the readable form "fluid overload" maps to that column, so the vector length never changes.
- The label `Peptic ulcer diseae` is misspelled in the data. The model's raw label is kept, and the knowledge catalogue resolves it to "Peptic ulcer disease" through a condition alias.

## Why it is only a baseline

- **The reported accuracy is meaningless.** The 4,920 rows contain only 304 distinct symptom patterns, so the held-out 30% is almost entirely made of rows the model has already seen, and it scores 100%.
- **The data is synthetic.** Every disease has a small fixed symptom set, unlike real presentations.
- **It forces one answer.** There is no uncertainty, no option to abstain, no "none of these", and no urgency (triage) output.
- **Coverage is narrow:** 41 conditions, and no age, sex, duration, severity or vital signs.
- **It has no clinical validation.**

RQ1 measures the proposed hybrid pipeline against this baseline on independent clinical vignettes, not on this dataset.
