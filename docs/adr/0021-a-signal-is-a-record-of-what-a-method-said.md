# 0021: A signal is a record of what a method said, not a claim about an outbreak

**Status:** Accepted (Phase 4)

## Context
The detectors produce alarms. What an alarm *is* decides most of the rest of the design, and the tempting answer is the wrong one: an alarm is not a statement that there is an outbreak. It is a statement that a named method, with named parameters, found a named day's count above the baseline it was using. Five methods run on the same series and they disagree, routinely, and that disagreement is a finding rather than a defect to average away.

Two specific temptations follow from getting that wrong.

The first is a *current state* — a table of "active outbreaks" kept up to date, where a row appears when something alarms and is removed when it stops. That table cannot be evaluated. Detection rate, time to detection and false alarms per month are all properties of the sequence of things the system said, and a store that only holds what it says now has thrown the sequence away. It also quietly rewrites history: an alarm that nobody liked disappears, and the system looks better than it was.

The second is *one best detector*. Picking one and hiding the rest is a research finding presented as a configuration default, before the research has been done. Worse, the detectors fail in different directions — C1 loses a slow rise into its own baseline, C3 keeps alarming for three days after a spike is over, the weekday baseline says nothing for its first five weeks — and an analyst who can see all five learns something a single verdict cannot tell them.

There is also a quieter problem with the counts themselves. `counts.series()` fills every day in a span, including days with no rows, because a baseline cannot have holes in it. But a day before the clinic was recording is not a day on which nobody came. A new installation, read naively, has six weeks of invented zeros behind it, and alarms on its own first real week.

## Decision
**A signal is an immutable record of one detector's output for one day: the method, its parameters, the count, the baseline, the threshold, the statistic, the definitions version, and when detection ran. Nothing is revised, nothing is removed, and no signal claims anything beyond what its method said.**

- **Every syndrome is watched on three streams** — triage alone, coded visits alone, and both together. The first is the early warning and the second the confirmation; the gap between them is the point of the pillar, and averaging them would close it.
- **All five detectors run, and all five are recorded.** The unique constraint is on (day, syndrome, stream, detector), so the same day judged twice writes nothing the second time and the original `detected_at` stands.
- **`detected_at` is kept apart from `occurred_on`.** The gap between them is time to detection, which is one of E3's measures; a single timestamp would make it unmeasurable.
- **The parameters are stored as text beside each signal.** An alarm whose tuning cannot be recovered is an anecdote. The parameters are also defaults in code rather than settings, so that changing them is a commit somebody reviews.
- **Every day is scored, not only the alarms.** A detector that reported only what it found could not be evaluated, and a chart could not show how close a quiet week came. Only the alarms are stored; the scores are recomputed, deterministically, from the true counts.
- **Detection is a batch job** (`scripts/detect.py`, `make detect`), not something an HTTP request does. It reads six weeks of history for every syndrome on every stream, and the answer for a day does not change once the day is over.
- **A stream is read back only as far as it has been recording.** `recording_since()` floors the lead-in at the stream's first recorded day, so a detector with less history than it needs returns no score rather than a guess. A clinic's first weeks therefore raise nothing, which is the honest answer.
- **The API says so.** Every list of signals carries the sentence "A signal is a count above a baseline, not an outbreak and not a diagnosis", and signals are readable by the public health analyst and the clinic administrator only — they contain counts, and counts are what the rest of this pillar is careful about.

## Consequences
- The signal table grows monotonically and is the experiment's data. E3 reads it directly: detection rate, time to detection, false alarms per month, per detector.
- An analyst sees several alarms for one event, from methods that disagree. That is the intended reading, and the screens have to present it as such rather than as five confirmations of the same thing.
- C3 and the CUSUM alarm for a day or two after a spike has passed, because both accumulate. That is what they are for, and the records show it plainly rather than suppressing the repeats.
- Nothing here is an acknowledgement workflow: a signal cannot be marked reviewed, closed or dismissed. If one is wanted, it belongs in a separate table that refers to the signal, leaving the signal itself as first written.
