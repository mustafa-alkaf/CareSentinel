# E5: the usability study

**Status: prepared, not run.** Everything below — the protocol, the tasks, the instruments, the
consent form, the scoring — is ready. What is missing is people, and no part of this repository
will invent them. `python -m scripts.score_usability` exits non-zero rather than print a study
that did not happen, and the one response file in `data/usability/responses` is marked
`"example": true` so it cannot be scored into a report by accident.

This document is therefore written as a protocol, in advance, which is also the honest order: a
study whose measures are chosen after the data is in is not measuring anything.

## What the study is for

The other experiments ask whether CareSentinel is right. E4 asked whether it is fast. This asks
whether a person can use it — and, specifically, whether the three claims this project makes in
its design survive contact with somebody who has not read the design:

1. **That a withheld count does not read as a zero or as missing data** (task A2). The whole
   population-health pillar rests on a hatched column meaning "we are not saying" rather than
   "nobody came". If it does not read that way, the design has failed, whatever the SUS score is.
2. **That a refusal is understood rather than merely obeyed** (task D2). The prescribing safety
   check stops a doctor. A doctor who cannot say *why* they were stopped will go looking for the
   override, which is how a safety feature becomes a click-through.
3. **That an assistant's answer is read as sourced rather than as authoritative** (task D3). The
   answer carries its citations. The question is whether anybody opens one.

These are comprehension questions, and a questionnaire cannot answer them. They are the reason the
study is observed rather than sent out as a survey.

## What it is not

- **Not a clinical validation.** The participants are peers, not clinicians, and a peer acting as
  a doctor tells you whether the screen is navigable, not whether the medicine is right.
- **Not a measure of whether the system is safe to use on patients.** Nothing here is.
- **Not a statistically powered comparison.** Five to ten participants cannot support a claim that
  one design beats another. The completion-rate interval at n=5 is roughly ±35 points, and every
  figure is reported with that interval so the width is visible rather than implied.
- **Not generalisable beyond the tasks.** Ten scripted tasks are not a working day.

## Participants

Five to ten. Each takes one role and does the three or four tasks written for it
([`data/usability/tasks.json`](../data/usability/tasks.json)). Recruit from peers; exclude anybody
who has worked on CareSentinel, because somebody who has seen the code cannot be surprised by it.

Record, for each participant: role assigned, how often they use clinical or administrative
software, and nothing else about them. No name, no email, no employer. The response file is keyed
by a code (`P1`, `P2`, …) and the code-to-person mapping is never written down at all — which
means a participant cannot later be un-enrolled by name, and the consent form says so.

## Procedure

Roughly 45 minutes per participant.

1. **Consent** ([`usability-consent.md`](usability-consent.md)), read and agreed before anything
   is opened. Recording is optional and the study runs without it.
2. **Set-up** (5 min). `./scripts/run-demo.sh`, open `/demo.html`, sign in as their role. The
   facilitator explains that the clinic and everybody in it are invented, and that the participant
   is not being tested — the system is.
3. **Tasks** (25 min), read from [`usability-facilitator-script.md`](usability-facilitator-script.md)
   **verbatim**. Each task is stated as something the participant wants, never as the steps to get
   it. The facilitator says nothing else until the participant is stuck.
4. **Single Ease Question** after each task, before the participant has rationalised it: "Overall,
   how difficult or easy was that task?", 1–7.
5. **SUS** (5 min), the ten published items, unaltered.
6. **Debrief** (10 min). The three comprehension questions are asked here if the tasks did not
   surface them, in these words: "There was a gap in one of those charts — what did you take it to
   mean?", "When it stopped you prescribing, what did you think had happened?", "Where did that
   answer come from?"

### Hints, and how they are recorded

The facilitator may give at most one hint per task, and only after 60 seconds of visible
stuckness. A hint names the goal again, never the control: "you are trying to find out whether
anything unusual happened", not "try the Signals tab".

A task completed after a hint is recorded as **`assisted`**, which is neither a success nor a
failure. This is the field most often collapsed into one or the other, and collapsing it is how a
study reports 90% completion for a system nobody could use unaided.

## Measures

| Measure | How | Why this one |
|---|---|---|
| Task success | Observed against the written criterion, as `success` / `assisted` / `failure` | The criterion is written before the study so the facilitator is not deciding afterwards what counted |
| Time on task | Seconds, from the end of the task statement to the success criterion | Only compared *between participants on the same task*; never against a target |
| Single Ease Question | 1–7, immediately after each task | Catches a task that was completed but hated, which success alone hides |
| System Usability Scale | 10 items, 1–5, at the end | The only reason to use a 1996 questionnaire: a published mean of ≈68 to compare against |
| What they said | Quoted, not summarised | The comprehension claims live or die here, and a summary is the facilitator's reading rather than the participant's words |

### How the numbers are read

- **The SUS is not a percentage.** 68 is not "68% usable"; it is the published mean across
  hundreds of studies, and a score is read against that distribution. The conversion to a
  percentile is strongly non-linear: 68 is the 50th percentile and 80 is about the 90th. The
  curved grade is reported because it is conventional, and it grades the published mean as a **D** —
  which is the honest reading of "average".
- **Every proportion carries an adjusted-Wald interval.** The textbook interval reports four
  successes out of four as 100% ± 0%, claiming certainty from four observations; this one reports
  100% (45–100), which is what four observations support.
- **Every mean carries a t-interval, not a normal one.** At five participants the multiplier is
  2.78, not 1.96; using 1.96 would report an interval 40% narrower than the evidence supports.

## Scoring

One JSON file per participant in `data/usability/responses/` (git-ignored except the example),
then:

```bash
cd apps/api
python -m scripts.score_usability --responses ../../data/usability/responses \
                                  --report ../../docs/experiments/e5-usability.json
```

The format is [`example-P0.json`](../data/usability/responses/example-P0.json). The scorer refuses
a file it cannot score rather than scoring round it: an outcome that is not one of the three, an
ease answer off the scale, a SUS response that is not ten items, a negative duration. The
arithmetic is in [`app/services/usability.py`](../apps/api/app/services/usability.py) and tested in
[`tests/test_usability.py`](../apps/api/tests/test_usability.py), including the reversed-item trap
that silently flatters a SUS score.

## Ethics

There is no ethics committee in the loop: this is a student project with peer participants, no
patient data, no clinical decisions and no personal data retained. That is an explanation of why
approval was not sought, not a claim that the standards do not apply. What is done instead:

- Informed consent in writing, including the right to stop at any moment and for any reason.
- No personal data recorded, so there is nothing to withdraw later and nothing to leak.
- A fictional clinic. Every patient in the demo database is invented, and the seeding script says
  so on every screen it fills.
- Recording is optional, deleted after transcription, and never a condition of taking part.

## Threats to validity, stated in advance

- **The facilitator built the system.** This is the largest threat and cannot be removed here. It
  is mitigated by reading the task statements verbatim, by the one-hint rule, and by quoting what
  participants said rather than summarising it — but a participant being watched by the author of
  the thing they are struggling with will be kinder than a user at a desk.
- **Peers are not clinicians.** A nurse would find the vitals form obvious or wrong in ways no peer
  can. The study measures navigability, not clinical fit.
- **Ten tasks are not a job.** Nothing here measures what happens on the fortieth patient of the
  day, which is when a clinical system is actually judged.
- **The demo clinic is tidy.** Twelve patients, no duplicate records, no misspelled names, no
  patient who insists they were seen last week. Real reception work is mostly those.
- **Small samples find big problems and miss small ones.** The often-quoted "five users find 85% of
  problems" assumes each problem is noticed by about a third of users, which is an assumption about
  the problems, not a property of the number five. It is not measured here and is not claimed.

## What will be reported

Whatever is found, including nothing. A study that reports a good SUS score and quietly drops the
comprehension tasks has reported its questionnaire and not its system. The three claims in "What
the study is for" are the result; the SUS is context.
