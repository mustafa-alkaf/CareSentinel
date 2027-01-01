# E3: outbreak detection, and what privacy costs it

The experiment behind **RQ3**. It asks two questions at once, because in this system they cannot be
separated: *how quickly and how reliably does each detector find an outbreak*, and *what does
suppressing the small counts do to that*.

```bash
cd apps/api && python -m scripts.evaluate_detection    # or: make detect-evaluate
```

No database and no model. The series are generated and seeded, so the command reproduces the
numbers exactly. The recorded result is
[experiments/e3-detection.json](experiments/e3-detection.json).

## Why simulated

Detection cannot be measured on a real clinic's data, because nobody knows which of its days were
outbreak days. There is no label. The standard answer, and the one used here, is to generate a
baseline whose shape is known, inject an outbreak whose start and size are known, and ask each
detector what it found.

This is a statement about the *methods*, not about this clinic: "given a series that behaves like
this, C2 finds a step of this size in about this many days". Where the real series behaves
differently, the numbers transfer no further than that.

## The series

Poisson counts around a weekday-shaped mean — Monday 1.45×, Tuesday 1.15×, the weekend 0.4× and
0.3× — because presentations are counts of independent arrivals, which is the assumption every one
of these detectors is built on.

**A real clinic is over-dispersed relative to Poisson.** Attendance clusters for reasons that have
nothing to do with an outbreak: weather, a bank holiday, a school term. That makes every
false-alarm rate below optimistic, and the report says so in its own `notice` field rather than
leaving it to be discovered.

Each scenario runs 200 series of 180 days. The outbreak, where there is one, starts on day 120 —
well after the longest lead-in any detector needs — so the comparison is between methods rather
than between warm-ups.

| Scenario | What is in it |
| --- | --- |
| control | Nothing. This is where the false-alarm rates come from. |
| step, small / large | Up to 0.5× or 1.5× the daily mean on the first day, level for 10 days |
| ramp, small / large | Building linearly to 0.5× or 1.5× over 14 days |
| epidemic curve | A sharp rise and a long tail over 21 days, peaking at 1.5× |
| rare syndrome, control / step | The same, on a syndrome seen about three times a day |

The last pair is where the suppression question is actually asked. On a syndrome with a dozen
presentations a day the publishable minimum of five is almost never reached, so suppression changes
nothing; on a rare one the quiet days fall below it and the published series stops agreeing with
the true one.

## The measures

- **Detection rate** — the share of outbreaks where at least one alarm fell on an outbreak day.
- **Time to detection** — for those, the days from the outbreak's first day to that alarm. A method
  that finds everything a fortnight late has found nothing worth acting on.
- **False alarms per month** — alarms per 30 scored days on the control series. Measured there and
  not on the outbreak runs, because a false-alarm rate measured on days adjacent to a real outbreak
  is measuring the detector's tail, not its specificity.

The whole experiment rests on one property: **detection is causal**. A day's score depends only on
that day and the ones before it, so running a detector once over a finished series gives exactly
what running it afresh every morning would have given. A test pins that for every detector at
several points in a series; without it the batch shortcut would be cheating.

## Results, on the true counts

200 runs a scenario. `found` is the detection rate, `late` the mean days from the outbreak's start,
`false` the alarms per month from the matching control.

| Scenario | | C1 | C2 | C3 | CUSUM | Weekday |
|---|---|---|---|---|---|---|
| control | false/month | 0.20 | 0.20 | 0.87 | **0.07** | 1.00 |
| step, small | found | 21% | 21% | 56% | 38% | **96%** |
| | late | 3.3 | 2.0 | 2.3 | 2.9 | 2.3 |
| step, large | found | 75% | 92% | **100%** | **100%** | **100%** |
| | late | 0.3 | 0.4 | 0.3 | 1.1 | **0.2** |
| ramp, small | found | 22% | 21% | 43% | 17% | **87%** |
| | late | 8.0 | 8.0 | 6.4 | 7.3 | 6.7 |
| ramp, large | found | 72% | 65% | 92% | 95% | **100%** |
| | late | 7.8 | 7.6 | 6.5 | 8.0 | **4.1** |
| epidemic curve | found | 59% | 59% | 98% | **100%** | **100%** |
| | late | 5.3 | 4.9 | 4.1 | 4.7 | **2.7** |

### What it shows

**No detector is best.** The weekday baseline finds the most — 96% of a step a single-day test
catches one time in five — and pays for it with fourteen times the CUSUM's false-alarm rate on a
common syndrome (1.00 a month against 0.07), and a little over twice on a rare one. The CUSUM is the quietest method by a wide margin and still
finds every large outbreak, but is the slowest to say so. C3 sits between them. Choosing among
them is choosing how many false alarms a clinic will tolerate per outbreak found, which is a policy
question, not a statistical one — and the reason all five are recorded
([ADR 0021](adr/0021-a-signal-is-a-record-of-what-a-method-said.md)) rather than one being made the
default.

**C1 and C2 are weak against a ramp, and the reason is structural.** Both find a large ramp around
70% of the time and take nearly eight days to do it, by which point the outbreak is most of the way
through its fortnight. A rise spread over two weeks never produces the single-day jump either test
is looking for, and lowering the threshold would buy it at the cost of the specificity that is
their only advantage.

**The gap between C1 and C2 is smaller than expected.** On a large step C2 is clearly better (92%
against 75%), which is the two-day lag doing exactly what it is for. Everywhere else they are
within a few points of each other. The lag matters on the *second* day of a sharp rise and barely
at all otherwise.

**A slow rise is found late by everything.** The best mean time to detection on a 14-day ramp is
4.1 days, and the worst is 8.0. An early-warning system for gradual outbreaks is not what any of
these methods is.

## What suppression cost

The published arm replaces every count between one and the minimum with a zero — which is what a
consumer given `null` does with it — and runs the same detectors on the result.

On a common syndrome, nothing happens: the threshold is never reached, so the two arms are the same
series. On the rare syndrome it is a different picture, and not the one the design expected.

| Rare syndrome | C1 | C2 | C3 | CUSUM | Weekday |
|---|---|---|---|---|---|
| Detection rate, true | 70% | 79% | 96% | 91% | 99% |
| Detection rate, published | 66% | 78% | 95% | 92% | 99% |
| False alarms/month, true | 0.67 | 0.70 | 2.49 | 0.32 | 0.73 |
| False alarms/month, published | **1.55** | **1.53** | **4.53** | **0.91** | **1.38** |

**Suppression is paid for in false alarms, not in missed outbreaks.** Detection barely moves — at
most four points, and within the noise of 200 runs. The false-alarm rate roughly *doubles* across
every method.

The mechanism is straightforward once seen. Zeroing the quiet days lowers the baseline mean and
flattens it, and a flat baseline has little standard deviation to divide by. An ordinary busy
Monday then looks aberrant against a week of invented zeros. The outbreak days are large enough to
survive suppression untouched, which is why detection holds; it is the *baseline* that suppression
damages, and the baseline is what specificity is made of.

This is the argument for [ADR 0020](adr/0020-detection-runs-on-true-counts-and-suppression-happens-on-publication.md),
measured rather than asserted. Detection inside the clinic runs on the true counts and is unaffected.
An outside analyst, given only what may be published, would be chasing about twice as many alarms
for the same outbreaks found — and would have no way of knowing it.

## Threats to validity

- **Poisson.** The single largest one, stated above. Real counts are over-dispersed, so the
  false-alarm rates here are a floor, not an estimate.
- **One outbreak per series, starting on a known day.** Real outbreaks overlap, and a detector that
  is still holding the last one behaves differently. C3 and the CUSUM in particular accumulate, and
  this design never asks them to accumulate two things at once.
- **The answer key is the injected days.** An alarm on the day *after* an outbreak ends counts as a
  false alarm here, which is harsh for the accumulating methods and makes C3's specificity look
  worse than an epidemiologist would judge it.
- **Suppression modelled as zero.** A consumer could instead drop the withheld days, or interpolate
  them. Zero is the common and the naive choice, and therefore the one worth measuring; the others
  are not measured here.
- **No seasonality.** A Farrington-style baseline handles year-on-year seasonal effects and needs
  years of history to fit. Nothing here has years of history, and a weekday baseline is not a
  seasonal one however it is described.
- **Detection rate is not the same as usefulness.** Finding 96% of outbreaks at one false alarm a
  month may be worse, for a clinic with one analyst, than finding 80% at one every three months.
  E3 reports both numbers and does not collapse them into a score.

## Next

The outbreak simulator is also what the analyst screens are demonstrated against, since a real
clinic's quiet weeks make for a dull dashboard. A comparison against the `surveillance` R package's
`earsC`, to confirm the reimplementation agrees with the reference on the same input, is the most
valuable remaining check on the arithmetic — and is not the same as validating the methods, which
the published literature has already done.
