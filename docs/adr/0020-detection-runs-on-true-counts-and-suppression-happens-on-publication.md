# 0020: Detection runs on true counts, and suppression happens on publication

**Status:** Accepted (Phase 4)

## Context
[ADR 0019](0019-a-surveillance-event-carries-no-way-back-to-the-patient.md) takes the identity out of a surveillance row. That is not the whole of the privacy problem. A count of one, in one district, on one day, in a small place, is a person — not because the row says who they are, but because there is only one of them. Somebody who knows their neighbour went to the clinic on Tuesday learns what syndrome they were counted under from a table that contains no identifier at all.

The usual answer is a minimum publishable count: below some threshold, print a blank. Two things usually go wrong with it.

The first is where it is applied. If the threshold is applied when the counts are *made*, the detection algorithms see blanks. A baseline fitted to a series where every quiet day reads as nothing is a baseline that has been told the quiet days were quiet in a particular way; an alarm raised off it is measuring the suppression. Worse, the suppression is then irreversible, so the question "how much detection did this cost us" can never be asked.

The second is that a blank beside a published total is not a blank. Publish a day's districts with one of them withheld and the total alongside, and the withheld number is one subtraction away. This is not a subtle attack — it is arithmetic, and it is the single most common defect in published health tables.

There is a third problem with no clean answer: differencing across *different* breakdowns of the same day. Publish Tuesday by district and Tuesday by age band, and the two margins constrain each other. Fully defending against that needs a query budget or noise, which is a different and much larger piece of machinery.

## Decision
**Suppression is a pure function applied at the boundary, not a property of the stored data. Detection, forecasting and every experiment read the true counts; nothing leaves the API without going through `suppress`.**

`app/services/counts.py` has two entry points and the split between them is the decision:

- `series()` reads the true counts from `surveillance_events`. Every bucket in the span is present, empty ones included: a series with holes in it cannot be fed to a baseline, and a day with nobody on it is a fact about that day.
- `suppress(series, minimum_count)` returns a new, published series. It is pure, takes the threshold as an argument, and never mutates what it was given.

Three rules, applied to each bucket on its own:

1. **Zero is published.** There is nobody in it to re-identify, and a reader who cannot tell "nobody came" from "we are not saying" cannot read the series at all.
2. **A count between one and the threshold is withheld**, with the reason beside it rather than as a bare `null`.
3. **Where a bucket's total is published and exactly one of its groups was withheld, the smallest published group is withheld too** — otherwise the first is the total minus the rest.

The threshold (`minimum_count: 5`) lives in the reviewed definitions file with the syndromes and the age bands, because it is the promise made to the people being counted rather than a tuning parameter.

Supporting choices, each narrowing the same attack:

- **One dimension at a time.** A series may be broken down by district, age band, sex or urgency, never by two at once. Crossing two multiplies the cells and divides the counts, which is how a table ends up mostly suppressed and still leaking through its own margins.
- **A triage series cannot be asked for by district.** It has none ([ADR 0019](0019-a-surveillance-event-carries-no-way-back-to-the-patient.md)), and an endpoint that answers `unknown` to that question invites a map that is wrong rather than empty.
- **A span cap** of 400 days per request.
- **No parameter turns suppression off, and no endpoint returns a `Series`.** The route reads, suppresses and returns, in that order; a test asserts that `suppress=false`, `minimum_count=1` and `raw=1` all change nothing.
- **Weeks are bucketed from the first day asked for**, not from Monday, so a leading part-week does not read as a drop.
- **Every published series reports how many of its counts were withheld**, so a chart can say so rather than look like a quiet month.

## Consequences
- E3 can run the same detection on the true series and the published one and report the difference. That is the experiment's "utility loss under suppression", and it only exists because suppression was kept out of the stored data.
- Aggregating to weeks is the cheap way to pay less of the cost: the same data that withholds seven daily counts withholds none of the weekly one. The published series says which it is, so nobody mistakes one for the other.
- Differencing two different breakdowns of the same bucket is not prevented, only narrowed. Stated here rather than implied: a clinic publishing this openly would need a query budget or calibrated noise, and this system is built for one clinic's analyst, not for open publication.
- The analyst sees a partly blank table on quiet days. That is the intended cost, and the reason each blank carries its reason.
