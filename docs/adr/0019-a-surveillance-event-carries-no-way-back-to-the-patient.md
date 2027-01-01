# 0019: A surveillance event carries no way back to the patient

**Status:** Accepted (Phase 4)

## Context
Population health is the third pillar, and it is the one that works on other people's data. The clinic's record exists because the people in it are being cared for; surveillance exists because somebody wants to know how many people arrived this week looking broadly like this. Those are different purposes, and the second one does not need to know who anybody is.

The tempting design is a view. Keep the record as it is, write a query that groups visits by week and district, and call the result surveillance. It is less code and it is always current. It is also the design where, a year later, a dashboard joins back to the patient to add a "drill down to the case" link, and nobody notices that the analytics role now reads the record. The join exists, so eventually somebody makes it.

The second tempting design is an event with the patient id in it, de-identified on the way out. That is worse, because the undoing is a `SELECT`: the data at rest is identifiable and the privacy is a property of the code that reads it, which is the kind of promise that is broken by a bug rather than by a decision.

There is a real tension with the usual engineering instinct here. A row you cannot trace is a row you cannot correct. If a diagnosis is entered in error and retracted, the count stays. That is a genuine cost and the right one to pay: surveillance is a weekly shape, not a case register, and a count that is wrong by one is not the failure mode worth designing against. The failure mode worth designing against is a clinic that cannot say, truthfully, that its surveillance data is not about anybody.

## Decision
**De-identification happens where the event is made, not where it is read. `surveillance_events` has no patient id, no encounter id, no date of birth, no address and no timestamp — only a date, an age band, a district, a sex, a syndrome and, for a triage, a level.**

What is stored instead of an identity:

- **An age band, not an age.** The bands are in the reviewed data file beside the syndromes, because they are the promise, and a promise that can be changed in a patch is not one.
- **A district, not an address.** The first three characters of the postcode, or the city where there is no postcode. The rest of the address never leaves the clinical record.
- **A date, not a time.** The hour somebody arrived is enough to single them out of a day's count, and no surveillance question is asked in hours.
- **A keyed digest, not a foreign key.** `source_digest` is a BLAKE2 keyed hash of the visit or assessment it came from. Its only purpose is that closing the same visit twice counts it once. There is nothing in the schema to join it to, and the key lives in configuration.

The digest is not a defence against an attacker who already holds the clinical record: somebody with the key and a *known* visit id can confirm that the visit was counted. That is the honest limit of it, and the reason the visit id never leaves the record rather than the reason to use something stronger.

Counting is a row per presentation and syndrome, not per patient. A presentation in two syndromes is two rows; every presentation is also counted under `all_presentations`, which is the denominator rates need and an indicator in its own right. Each row carries the version of the definitions that counted it, because a series counted under two versions of a definition is two series.

Two things are counted, a few days apart, and the difference is the point of the pillar:

- a **triage**, when somebody answers the interview, before anybody has seen them — anonymous by construction, which is why it has no district and appears in time series but never on a map, and
- an **encounter**, when a doctor finishes and codes a visit — late and comparatively certain.

The count lands in the same transaction as the thing it counts. A presentation that was seen is exactly what surveillance counts, so if the visit is not closed there is nothing to count. That is deliberately unlike the model-call log, which is a fact about a model and commits on its own.

## Consequences
- Surveillance can be given to an analyst, exported, or published under suppression without a review of what is in it, because there is nothing in it.
- A retracted diagnosis leaves its count behind. Accepted, above.
- Re-deriving the series under new definitions means re-reading the clinical record, which is a privileged operation and is meant to be.
- The early signal has no geography. A map is built from coded visits; the interview's series is national, which is what it honestly is.
