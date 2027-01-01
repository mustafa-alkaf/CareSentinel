# The combined condition knowledge base

90 conditions, 1,164 findings, assembled from three sources so that a symptom checker can do the
two things the original dataset could not: weigh a finding by how often it actually accompanies a
condition, and **refuse to answer** when the findings say almost nothing.

| File | What it is |
|---|---|
| `conditions.json` | Per condition: ICD-10 code, sources, presentation frequency **and where it came from**, age and sex distribution, and P(finding \| condition) |
| `evidence.json` | Every answerable finding with its question wording, and for a canonical finding, the source evidence it was assembled from |
| `crosswalk.json` | The hand-written mappings between three vocabularies that were never meant to meet. **Reviewed by nobody**, and committed in one place so it can be argued with |
| `sources.json` | Every input file with its SHA-256, so any number here traces to the bytes behind it |

Rebuild with:

```bash
cd apps/api
python -m scripts.fetch_conditions       # ~180 MB, checksum-verified, not committed
python -m scripts.build_condition_kb     # writes this directory
```

## Why there are three sources

The original dataset holds 4,920 rows describing **304 distinct symptom profiles** over 41
conditions, with no notion of how common any of them is. Asked about a fever it answered AIDS at
0.887; asked about nothing at all it diagnosed haemorrhoids at 1.000. That is not a tuning problem:
a discriminative model over idealised profiles has never been asked about one symptom, and with
almost no features set it returns whatever its intercepts prefer.

| Source | Contributes | Cannot tell you |
|---|---|---|
| **DDXPlus** (Fansi Tchango et al., NeurIPS 2022; CC-BY, [figshare](https://doi.org/10.6084/m9.figshare.20043374)) | 49 ICD-10-coded conditions, 223 evidences — symptoms **and** antecedents like smoking — estimated over 1,025,602 synthetic patients with age and sex | What walks into a clinic. Its class frequencies are better than uniform (URTI and viral pharyngitis on top, Ebola at the bottom) but HIV initial infection at 2.8% of presentations is a research set. Chest, respiratory and cardiac heavy: no dermatology, no hepatology, no endocrinology |
| **Disease-Symptom Knowledge Database** (Wang, Chused, Elhadad, Friedman, Markatou; AMIA 2008, [Columbia DBMI](https://people.dbmi.columbia.edu/~friedma/Projects/DiseaseSymptomKB/index.html)) | The only real clinical data here: 134 diseases with symptom associations extracted by MedLEE from New York Presbyterian discharge summaries, and how often each was recorded | How often a disease is the **reason somebody came in** — see below |
| **Medicine Recommendation System Dataset** (Kaggle; licence unclear, see [the data card](../../docs/data-card.md)) | The 41 conditions the other two have none of: the hepatitides, thyroid disease, the skin conditions, malaria, typhoid, dengue. Also the baseline every published number in this project is measured against | Almost anything quantitative. Five to ten idealised profiles per condition |

Only **three** conditions overlap by name between DDXPlus and the original set, which is why
combining them was worth doing rather than simply replacing one with the other.

## The thing that went wrong, and is worth knowing

The Columbia counts are real clinical data, and they are **the wrong quantity**. They count
diseases *recorded in a discharge summary*, comorbidities included: most admitted patients have
hypertension, few were admitted because of it. Used as a prior, hypertension took 10% of the
probability mass and became the leading explanation for a headache with a fever and a stiff neck.

Normalising per source did not fix it, because it is not a scale error. So Columbia's frequencies
are recorded as `columbia_crosscheck` — evidence that a condition and its symptoms are real, and a
figure the write-up can compare against — and **never** as a presentation frequency. Conditions
with no presentation-frequency source are given the median of their group, and `prevalence.source`
says `none` so that this is visible rather than assumed.

## What it still cannot do

- **Meningitis is not in it.** Nor appendicitis, nor ectopic pregnancy, nor most of the things a
  triage system most needs to catch. That is what the red-flag rules are for
  ([`data/triage/`](../triage/)), and it is why they set the floor under every urgency and no model
  can overrule one.
- **Two of the three sources are synthetic**, and combining synthetic with synthetic does not
  produce realism.
- **The crosswalk is unreviewed.** Every line in it is a judgement call by somebody who is not a
  clinician. `urinary_symptoms` mapping five Kaggle symptoms onto one finding is a guess; so is
  treating six DDXPlus pain sites as "chest pain".
- **The original set's coverage is thin where it matters.** Urinary tract infection lists urinary
  symptoms and nothing else — not fever — so a urinary complaint with a fever still does not rank
  it first. No smoothing parameter fixes a dataset that never wrote the symptom down.
- **Naive Bayes assumes findings are independent given the condition**, which is false. Crushing
  pain and pain radiating to the jaw are not independent observations. What that costs is
  calibration: a posterior of 0.9 is a ranking signal, not a 90% chance.

## What has been measured

[E6](../../docs/e6-conditions.md) ranked DDXPlus's held-out patients and reported the result:
top-1 **0.747** from three findings, **0.585** from two, and **0.955** given a patient's whole
recorded interview, over all 134,529 of them. It also settled two of the thresholds above — the two-finding floor is where
the score changes sign, and the divergence threshold never fires at all — and found that the
likelihood floors move the error by about one point across their entire grid.

Those numbers come from the split of the simulator that supplied this knowledge base's priors and
most of its likelihoods, so they measure self-consistency, not whether it works on people. **The 41
conditions from the profile-based source have no patients in DDXPlus**, which means every condition
in the app with educational guidance attached is, as of today, unmeasured.
