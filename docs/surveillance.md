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

## Configuration

| Setting | Default | Notes |
| --- | --- | --- |
| `SYNDROME_DEFINITIONS_PATH` | `data/surveillance/syndromes.yaml` | Loaded once at startup. |
| `SURVEILLANCE_DIGEST_KEY` | a development value | At least 16 characters; set it in production. Changing it re-counts visits closed after the change, since the digest no longer matches. |

## Still to come

Detection (EARS C1/C2/C3, CUSUM, a seasonal baseline) writing to `outbreak_signals`, short-range forecasting, the analyst dashboard and map, an outbreak simulator, and the E3 experiment: detection rate, time to detection, false alarms per month, and how much of each is lost to suppression.
