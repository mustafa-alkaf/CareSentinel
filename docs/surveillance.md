# Syndromic surveillance

The third pillar of CareSentinel asks a different question from the other two. The clinic platform asks *what is wrong with this person*; the assistant asks *what does the evidence say about it*. Surveillance asks *how many people arrived this week looking broadly like this, and is that more than it should be* — and it has to answer without knowing who any of them are.

This page covers the first half of that: how a visit or a triage becomes a count. Detection, forecasting and the analyst's screens build on it and are documented as they land.

## What is counted

Two things, a few days apart, and the gap between them is the reason the pillar exists at all.

| | When it is recorded | What it knows | What it is good for |
| --- | --- | --- | --- |
| **Triage** | The moment somebody finishes the symptom interview, before anybody has seen them | Symptoms, the urgency the pipeline decided, an age band if they gave their age | Early and noisy. This is the early-warning series. |
| **Encounter** | When a doctor finishes and codes a visit | ICD-10 diagnosis codes, age band, district, sex | Late and comparatively certain. This confirms. |

A triage is anonymous by construction — nobody has registered, so there is no address to take a district from and none is stored. It therefore appears in time series and never on a map. That is an honest limitation rather than a gap to fill: the series is real, it just has no geography.

Each presentation is counted under **every** syndrome it matches, and also under `all_presentations`. That last row is the denominator. Rates need it, and the count of everybody who came through the door is an indicator in its own right: a week where influenza-like illness doubles because attendance doubled is a different week from one where it doubles on its own.

## Syndrome definitions

The definitions live in [data/surveillance/syndromes.yaml](../data/surveillance/syndromes.yaml), beside the red-flag rules and the formulary, for the same reason: a clinician can read them, disagree with them, and change them without touching code. Six syndromes are defined — influenza-like illness, acute respiratory, gastrointestinal, fever with rash, acute neurological and acute jaundice.

Each one is matched two ways, because the two things being counted speak different languages:

- **From symptoms**, for a triage. A definition is a conjunction of alternative lists: every clause must be satisfied, and a clause is satisfied by any one of its symptoms. Influenza-like illness is *(high fever or chills) and (cough or sore throat)* — a fever alone is not influenza-like illness, and neither is a cough alone.
- **From ICD-10 prefixes**, for a coded visit. `J11.1` starts with `J11`, so it is influenza-like illness; `A09` is gastrointestinal; `E11.9` is neither, and a visit that matches nothing is still counted in the denominator.

The file also carries the age bands and the privacy parameters, and every stored row records which version of the file counted it. A series counted under two versions of a definition is two series, and pretending otherwise is how a definition change becomes an outbreak.

A malformed file is a startup failure, not a silent fallback. `app/main.py` loads the catalogue when the API starts and logs its version; the validators reject an unknown key, an empty clause, a bad prefix, unsorted or negative age bands and a missing minimum count. The tests cover six separate ways of getting it wrong.

## What is not stored

`surveillance_events` has no patient id, no encounter id, no date of birth, no address and no timestamp. Not hidden behind a permission — absent from the table ([ADR 0019](adr/0019-a-surveillance-event-carries-no-way-back-to-the-patient.md)). What stands in for each of them:

- an **age band** (`0-4`, `5-14`, `15-24`, `25-44`, `45-64`, `65+`, or `unknown`) instead of an age or a birth date;
- a **district** — the first three characters of the postcode, or the city where there is none — instead of an address;
- a **date** instead of a timestamp, because the hour somebody arrived can single them out of a day's count and no surveillance question is asked in hours;
- a **keyed BLAKE2 digest** of the visit or assessment instead of a foreign key. Its only job is that closing the same visit twice counts it once. It is not reversible, the key is application configuration, and there is nothing in the schema to join it to.

The cost is real and was accepted: a diagnosis entered in error and later retracted leaves its count behind, because there is no way back to the row to correct it. Surveillance is a weekly shape, not a case register.

## Where it happens

The count is written in the same transaction as the thing it counts — `POST /appointments/{id}` when a visit is completed, and `POST /assistant/interview/decide` when a triage is decided. If the visit is not closed, there is nothing to count; if the count cannot be written, the visit is not closed either. `store()` skips any syndrome already recorded for that digest, so replaying a request adds nothing.

This is deliberately unlike the model-call log, which commits on its own connection ([ADR 0014](adr/0014-every-model-call-goes-through-one-gateway.md)): that is a fact about a model and survives a failed request, whereas a surveillance count is a claim about a presentation that happened.

## Reading the counts back

Two endpoints, both restricted to the public health analyst and the clinic administrator:

| Endpoint | What it gives |
| --- | --- |
| `GET /api/v1/surveillance/definitions` | The syndrome definitions, the age bands, the notice and the publishable minimum — what every number was counted under |
| `GET /api/v1/surveillance/counts` | One syndrome over time: `syndrome`, `starting`, `ending`, `source`, `interval` (day or week) and one optional `dimension` (district, age band, sex or urgency) |

Counting and publishing are separate functions, and the separation is the design ([ADR 0020](adr/0020-detection-runs-on-true-counts-and-suppression-happens-on-publication.md)). `counts.series()` reads the true numbers, with every bucket present including the empty ones, because a series with holes in it cannot be fed to a baseline. `counts.suppress()` is a pure function that turns a series into what may leave the API:

1. **Zero is published.** A reader who cannot tell "nobody came" from "we are not saying" cannot read the series.
2. **A count between one and the minimum is withheld**, with the reason beside it rather than as a bare `null`.
3. **Where a bucket's total is published and exactly one group was withheld, the smallest published group goes too** — otherwise the first is the total minus the rest. This is the rule that is usually missing, and without it the table is suppressed while the numbers are still one subtraction away.

Detection and the experiments will run on the true series; only the API suppresses. That is what lets E3 run the same algorithm on both and report what the protection cost. There is no parameter that turns it off and no endpoint that returns a true series; a test asserts that `suppress=false`, `minimum_count=1` and `raw=1` change nothing.

A few things are narrowed rather than solved, and are worth saying plainly: one dimension may be asked for at a time, never two crossed; a triage series cannot be asked for by district, because it has none; a request covers at most 400 days. Differencing two *different* breakdowns of the same day is still possible, and defending against it properly needs a query budget or calibrated noise — out of scope for one clinic's analyst, and said here rather than implied.

Aggregating to weeks is the cheap way to pay less for suppression: the same data that withholds seven daily counts withholds none of the weekly one. Every published series reports how many counts it withheld, so a chart can say so instead of looking like a quiet month.

## Detection

Five detectors run over the true counts. Four are published methods, reimplemented here rather than taken from a library so that the exact variant is visible and citable.

| Detector | Baseline | What it is for | What it misses |
| --- | --- | --- | --- |
| **C1** | The previous 7 days | The CDC's Early Aberration Reporting System, after Hutwagner et al. (2003). A sharp single-day rise. | A slow rise: yesterday is in its baseline, so a week of creeping increase becomes normal |
| **C2** | 7 days, ending 3 days ago | The same test with a two-day gap, so the start of an outbreak is not part of its own baseline | A rise too small for any single day |
| **C3** | C2's statistic, over 3 days | Accumulates what each of three days had above one deviation. Finds the slow start. | Keeps alarming for two days after a spike has passed — by design |
| **CUSUM** | C2's standardisation | A one-sided cumulative sum, reset after it alarms. Notices a small rise held for a week. | Sharp one-day spikes it has not had time to accumulate |
| **Day of week** | The same weekday in recent weeks | A Monday judged against Mondays | Says nothing for its first five weeks |

Each returns a score for **every** day — the baseline, the statistic, and the count it would have taken to alarm — not only for the days it alarmed on. A detector that reported only its alarms could not be evaluated, and a chart could not show how close a quiet week came.

Two things found by writing the tests are worth recording, because both contradict what the design assumed:

- **A seven-day baseline already holds one of each weekday**, so a clinic that is reliably busy on Mondays does *not* alarm every Monday under C1 or C2. What the weekday baseline buys is not the pattern but the width: against five Mondays of 20 a Monday of 24 stands out, and against a week averaging seven with a wide spread it does not.
- **A flat baseline has no standard deviation**, against which any rise at all is infinitely many deviations. The floor (`SIGMA_FLOOR = 1.0`) is what stops a series of zeros alarming on its first single case. It is a choice, not a result, and it is the parameter to quarrel with first.

`make detect` runs every detector over yesterday, and `python -m scripts.detect --from … --to …` backfills a span, oldest first, judging each day as it would have been judged on the day. Detection is a batch job: it reads six weeks of history per syndrome per stream, and the answer for a day does not change once the day is over.

An alarm is recorded in `outbreak_signals` with its method, parameters, count, baseline, threshold, statistic, definitions version and the time detection ran — and is never revised or removed ([ADR 0021](adr/0021-a-signal-is-a-record-of-what-a-method-said.md)). The gap between `detected_at` and `occurred_on` is the time to detection, which is one of E3's measures. `GET /api/v1/surveillance/signals` lists them, with the sentence that matters attached: *a signal is a count above a baseline, not an outbreak and not a diagnosis.*

A day before the clinic was recording is not a day on which nobody came. `recording_since()` floors each stream's lead-in at its own first recorded day, so a detector with less history than it needs returns no score instead of a guess, and a new installation raises nothing in its first weeks.

## Forecasting

`GET /api/v1/surveillance/forecast` gives the next few days (up to a fortnight) with an interval
around each. A forecast here is deliberately *not* a prediction that an outbreak is coming — it is
what an **uneventful** continuation of this series looks like, which makes it two things at once: a
staffing number, and a baseline an analyst can hold the next two weeks against.

Two methods, both explainable in one line, because an analyst has to be able to say where a number
came from:

| Method | What it is |
| --- | --- |
| **Poisson regression** (default) | Counts on six weekday indicators and a linear trend, fitted with `PoissonRegressor`. Poisson because these are counts; the log link keeps the forecast positive and makes the trend multiplicative. |
| **Seasonal naive** | Each weekday as the mean of that weekday in recent weeks. No fitting, nothing to go wrong, and a strong baseline at short horizons. |

The interval is the Poisson predictive interval at the fitted mean, reported at 90% rather than 95%
because a 95% interval on a mean of three is `[0, 7]`, which tells nobody anything. **It leaves out
parameter uncertainty**, so it is narrower than a fully Bayesian one — which is why the response
carries the coverage the method *achieved* on held-out weeks next to the coverage it claims. Every
forecast is returned with that backtest: rolling origin, a week at a time, forecasting only from
what came before each origin.

Two findings worth recording, both from writing the tests:

- **The log link buys nothing against a linearly growing clinic.** A Poisson regression assumes
  growth is multiplicative; a clinic taking on a fixed number more people each week is not that, so
  over five months the fitted trend ends up slightly *behind* the plain weekday means rather than
  ahead of them. The model is not wrong — its growth curve is. On a settled series it is the better
  of the two, by a little.
- **An outbreak in the history makes the forecast worse, and that is the point.** Feed an eventful
  series to a picture of an uneventful continuation and it misses; the interval it misses by is
  exactly what makes it something to hold a week against.

A forecast is **suppressed on the same rule as a count**: an expected value below the publishable
minimum is a small count by another name, so it is withheld with its reason rather than published
as a decimal ([ADR 0020](adr/0020-detection-runs-on-true-counts-and-suppression-happens-on-publication.md)).
A series with fewer than four weeks behind it is refused outright — a guess would be worse than
nothing.

## The analyst's screens

`/surveillance`, for the public health analyst and the clinic administrator. One filter row —
syndrome, stream, breakdown, day or week, how far back — scoping everything below it: three figures
(counted, withheld, alarms), the series, the next week, the signals and the definitions.

The chart is inline SVG, one series, so there is no charting dependency and no legend to read.
Three things it is careful about:

- **A withheld count is drawn as a hatched full-height column, not as a missing bar.** A
  zero-height bar would stand for "nobody came" and "we are not saying" alike, and telling those
  apart is the entire reason the blank carries a reason.
- **An alarm is a marker *and* a label**, in the accessible name of the bar, in the read-out line
  and in the table — never the colour alone.
- **Every number is reachable without the chart.** The table view is the chart's accessible twin,
  and it is the only form the breakdown is shown in: summing a column with withheld cells in it
  would produce a number nobody can stand behind.

Choosing the interview stream withdraws the district breakdown and says why, rather than offering
it and then refusing it.

`python -m scripts.seed_surveillance` writes a generated history — the same simulator E3 is
measured with — so the screens have a baseline, a weekend pattern and one outbreak to look at. It
is fabricated and says so: the digests are random and the counts come from a Poisson generator. A
real clinic's surveillance makes for a dull demonstration, and inventing the demonstration is
honest in a way that dressing up real counts would not be.

## Configuration

| Setting | Default | Notes |
| --- | --- | --- |
| `SYNDROME_DEFINITIONS_PATH` | `data/surveillance/syndromes.yaml` | Loaded once at startup. |
| `SURVEILLANCE_DIGEST_KEY` | a development value | At least 16 characters; set it in production. Changing it re-counts visits closed after the change, since the digest no longer matches. |

## Still to come

A map — which needs district boundaries this project does not have, so the geography is a table for now. The remaining measurement is: a comparison of this C1/C2/C3 implementation against the `surveillance` R package's `earsC` on the same input, to confirm the arithmetic agrees with the reference. A Farrington-style seasonal baseline needs years of history this clinic does not have.
