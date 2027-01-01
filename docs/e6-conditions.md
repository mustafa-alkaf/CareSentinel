# E6: do the hand-set thresholds survive contact with held-out patients?

The condition knowledge base was built because the classifier before it answered **AIDS** for a
single reported fever. The fix worked, but every number behind it — the likelihood floors, the
shrinkage, the threshold for answering at all — was **set by hand** until this experiment, chosen
to make a handful of clinical pictures come out sensibly. That is a reasonable way to start and an
indefensible way to finish, so E6 is where those numbers stop being asserted.

It produced four results, and one of them contradicted the code.

1. **Refusing to answer from one symptom is correct, and now measured.** Answering from a single
   finding puts the wrong condition at rank 1 **51.1% of the time**, and leaves the truth outside
   the top three **32.4%** of the time. The refusal the user sees is not caution for its own sake;
   it is the only defensible response to those numbers.
2. **The two-finding floor is where the evidence puts it.** Under the stated cost of a wrong
   answer, the score crosses from negative to positive exactly between one finding and two. The
   hand-set value was right, and now rests on measurement rather than on taste.
3. **The divergence threshold never fires.** Every value from 0.0 to 0.1 produced identical
   results in every regime. `MINIMUM_DIVERGENCE` is not a tuned parameter; it is an untested guard,
   and the code now says so.
4. **The likelihood floors were left alone on purpose.** The sweep's winner beat the defaults by
   about one percentage point, on a signal that is confounded for the parameter it differs in.
   Adopting it would have made the next reader believe a number had been measured when it had not.

The headline figures, on the **134,529-patient held-out test split**: top-1 **0.747** from three
findings, **0.585** from two, **0.955** given a patient's entire recorded interview. Read on for why
the last of those is a much weaker claim than it looks.

## What this can and cannot establish

This is the most important section in the document, and it limits everything below it.

DDXPlus supplied this knowledge base's **prevalence priors and most of its likelihoods**. Scoring
the ranking on DDXPlus's held-out split therefore measures whether the ranking recovers the process
that generated it — self-consistency on a genuinely held-out sample of patients, not external
validity. A high number here means the arithmetic works and that one setting beats another. It is
**not** evidence that the thing works on patients.

Three further limits, each of which bites:

- **The patients are synthetic.** DDXPlus is produced by a rule-based simulator from a commercial
  knowledge base. No real person is in the split and no real clinic's case mix either.
- **The 41 profile-sourced conditions do not appear at all.** Fungal infection, Chicken pox, Drug
  Reaction and the rest of the original dataset's conditions have no patients in DDXPlus. Nothing
  here says anything about how well they are ranked, and `UNLISTED_LIKELIHOOD_PROFILES` — the floor
  that governs them — **cannot be measured by this experiment**. The sweep's apparent preference
  for a different value is measuring how loudly those conditions intrude as distractors into a
  DDXPlus differential, which is a different question.
- **A DDXPlus patient has answered a full interview.** The median patient arrives with **20
  findings**. Nobody types twenty symptoms into a symptom checker. Scoring on the full record
  measures the ranking in its easiest possible regime, which is why the headline result here is a
  curve over how much the patient has said rather than a single number.

## Method

```bash
make conditions-sweep      # validate split, 8,000 patients, 27 likelihood settings + 15 thresholds
make conditions-evaluate   # test split, run once, with the setting the sweep chose
```

The sweep runs on **validate** and the test split is run **once**. `scripts/evaluate_condition_kb.py`
refuses `--sweep --split test` outright, because running a sweep on the test split and reporting
the best cell is how a held-out split stops being held out.

Each patient's recorded evidence keys are translated through the committed crosswalk into findings,
deduplicated, and ranked. The patient's recorded `PATHOLOGY` is matched to a condition by
normalised name; a pathology the knowledge base does not hold is counted separately and **not**
scored as a miss, because counting it as a failure would confuse "got it wrong" with "never had it".

### Truncation, and why it is the headline

`findings_limit` keeps only the first N findings a patient reported, and every headline figure is
reported at a value of it. The recorded order is the simulator's interview order rather than a real
consultation, so this is a proxy — but it is a proxy for the regime the product is used in, and for
the regime the reported bug lived in. The alternative, scoring only on the full twenty-finding
record, would report a number from a situation that never arises in the app.

### The cost of being wrong, stated rather than implied

Ordering a grid needs one number, and accuracy alone will not do:

- Selecting on **accuracy given an answer** rewards a setting that abstains on everything hard and
  answers only the easy cases.
- Selecting on **accuracy over all patients** makes abstaining score zero and a wrong answer score
  zero too, so "always answer" is free and the threshold is pointless.

So the harness scores `right − 3 × wrong`, where `WRONG_ANSWER_COST = 3` says that putting the
wrong condition at rank 1 is three times as bad as saying "not enough information". **That is a
value judgement and not a measurement.** It is written down in one place so it can be argued with,
and the risk–coverage numbers are reported beside every selection so a reader can pick differently.

The score is reported against **both** top-1 and top-3. The app shows a ranked differential of five
with a probability on each and "not a diagnosis" above it; judging that on top-1 holds it to a claim
it does not make, and judging it on top-5 lets anything through. The choice changes which threshold
wins, which is exactly why both are published.

## Results

### How much a patient has to say before an answer is worth giving

Validation split, 8,000 patients, `minimum_findings` forced to 1 so that every regime answers and
can be seen. From `abstention_sweep` in
[`e6-conditions-sweep.json`](experiments/e6-conditions-sweep.json):

| Findings given | Answered | Wrong at rank 1 | Truth outside top 3 | Score (top-1) | Score (top-3) |
|---:|---:|---:|---:|---:|---:|
| 1 | 8,000 | **0.511** | 0.324 | −1.043 | −0.295 |
| 2 | 8,000 | 0.422 | 0.192 | −0.687 | **+0.231** |
| 3 | 8,000 | 0.248 | 0.066 | +0.006 | +0.738 |
| 5 | 8,000 | 0.131 | 0.029 | +0.476 | +0.883 |

### The same curve on the held-out test split

All **134,529** test patients, at the shipped defaults, from
[`e6-conditions.json`](experiments/e6-conditions.json). Intervals are Wilson at 95%, and they are
narrow because the sample is large — narrow intervals around a number whose *meaning* is limited,
which is the recurring shape of this experiment.

| Findings given | Abstained | Answered | Top-1 | 95% interval | Top-3 |
|---:|---:|---:|---:|:--|---:|
| 1 | **100%** | 0 | — | — | — |
| 2 | 0% | 134,529 | 0.585 | [0.582, 0.588] | 0.813 |
| 3 | 0% | 134,529 | 0.747 | [0.745, 0.749] | 0.924 |
| 4 | 0% | 134,529 | 0.831 | [0.829, 0.833] | 0.947 |
| 5 | 0% | 134,529 | 0.867 | [0.865, 0.869] | 0.947 |
| 8 | 0% | 134,529 | 0.910 | [0.908, 0.911] | 0.963 |
| 12 | 0% | 134,529 | 0.932 | [0.931, 0.933] | 0.991 |
| 20 | 0% | 134,529 | 0.952 | [0.951, 0.953] | 0.999 |

Test agrees with validation to within a few thousandths at every row, which says the thresholds
were not overfitted on validate — and also how little there was to overfit, given that the sweep
moved the error by a single point across its whole grid.

**This table is the answer to the original complaint.** One symptom is wrong at rank 1 half the
time. The old classifier answered anyway, with a confident label and no differential; this one
refuses, and the refusal is the right call by a wide margin under any cost that penalises being
wrong at all.

The sign change under top-3 scoring falls **exactly between one finding and two**, which is where
`MINIMUM_FINDINGS` already sat. Under strict top-1 scoring the floor would be three. The product
presents a ranked differential, so top-3 is the claim being scored and the value stands — but it
stands on this table now, and a reader who thinks top-1 is the fair criterion has the number to
argue with.

### The abstention threshold that does nothing

| `minimum_divergence` | 0.0 | 0.01 | 0.02 | 0.05 | 0.1 |
|---|---|---|---|---|---|
| Result, in every regime tested | identical | identical | identical | identical | identical |

Every cell is identical to four decimal places: at one finding the score is −1.043 for all five
thresholds, at two −0.687, at three +0.0065, at five +0.4765.
The Jensen–Shannon divergence between prior and posterior is a median of **0.945** from a
single DDXPlus finding, so a threshold of 0.02 is far below anything observed. It is kept in the
code because a finding from the profile-based half could in principle leave the posterior flat
where a DDXPlus evidence key never does — but that is a hypothesis, not a result, and the constant's
comment now describes it as an untested guard rather than a tuned parameter.

### The likelihood floors

The 27-setting sweep moved the rank-1 error at three findings from **0.2484 to 0.2599** — about
**one percentage point across the entire grid**. The best cell is
`unlisted_estimated=0.001, unlisted_profiles=0.2, shrinkage=4.0`, against the hand-set
`0.005, 0.1, 4.0`; it differs mostly in `unlisted_profiles`, which — as set out above — this
experiment **cannot measure**, because the conditions that floor governs have no patients here.
What the sweep would be rewarding is those conditions intruding less as distractors, which is not
the question the parameter exists to answer.

**The defaults are therefore unchanged**, and that is a finding rather than an omission: in this
regime the likelihood floors are not the lever they were assumed to be. Adopting a one-point
improvement selected on a confounded signal would be worse than leaving them alone, and would have
made the next person believe the number had been measured.

### The full recorded interview

Given every finding a patient reported — a median of 18 usable ones — the test split gives top-1
**0.955**, top-3 **0.993**, top-5 **0.9992**. Of 134,529 patients, **107** had the true condition
outside the returned five, and none were abstained on.

Every evidence item was recognised: `share_recognised` is **1.000**. That single number is the
clearest statement of what this experiment is. The knowledge base holds DDXPlus's own evidence
vocabulary, so the split is testing it against its own terms, and a 0.955 here is a statement about
arithmetic rather than about medicine.

## What E6 does not settle

- **Whether it works on people.** Nothing here involves a real patient. The route to that is a
  clinical vignette set with an independent reference standard, which this project does not have.
- **The 41 profile-sourced conditions**, including every condition in the app that has educational
  guidance attached. They have no held-out patients anywhere in this project.
- **Whether a refusal is useful**, as opposed to correct. The table says refusing at one finding
  avoids a wrong answer; it does not say whether the follow-up questions the app offers instead are
  answerable by the person reading them. That is [E5](e5-usability.md), and it needs participants.
- **The ranking of conditions nothing describes.** `headache, fever, stiff_neck` still returns no
  meningitis, because no source in the combination contains it. No threshold fixes a gap in the
  data, and E6 cannot see the gap at all — a condition with no patients and no entry is invisible
  to both the knowledge base and its evaluation.
