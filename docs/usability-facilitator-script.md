# Facilitator script (E5)

Read the words in quotes **verbatim**. Improvising a task statement is how a study ends up
measuring whether somebody can follow instructions. The protocol is
[e5-usability.md](e5-usability.md); the tasks are
[`data/usability/tasks.json`](../data/usability/tasks.json), and this script is its spoken form.

## Before they arrive

```bash
./scripts/run-demo.sh --fresh          # a clean clinic: today's queue, nothing half-done
```

Open `http://127.0.0.1:5173/demo.html` and leave it on the role picker. Have a timer, the consent
form, and a blank response file copied from
[`example-P0.json`](../data/usability/responses/example-P0.json) with the `"example"` line removed
and a fresh participant code in place.

Check before every session: the queue has patients waiting, the surveillance charts have at least
one withheld count and one alarm, and that **Aisha Rahman (CS-DEMO-0001)** still has her
penicillin allergy recorded — she is the patient D2 is built around, because amoxicillin is a
penicillin and the check is by drug class rather than by name. If a previous session changed the
data, `--fresh` it.

## Opening (read this)

> "Thanks for doing this. Before anything else — I built this, and I want to be clear that you are
> not being tested. The system is. If something is confusing, that is the most useful thing that
> can happen in the next half hour.
>
> Everything in here is invented. Invented patients, invented doctors, invented test results. It
> runs on this laptop and nothing goes anywhere.
>
> I am going to give you a few things to get done, and then mostly stay quiet — not to be awkward,
> but because if I help you I learn nothing about whether the screen works. If you get properly
> stuck I will remind you what you are after, but I will not tell you where to click.
>
> Please say what you are thinking as you go. What you expected, what surprised you, what annoyed
> you. You can stop at any point, and you do not have to say why.
>
> Any questions before we start?"

Then: consent form, signed. Then sign them in as their role from `/demo.html`.

## During a task

- Start the timer when you stop speaking.
- Say nothing. Silence feels much longer to you than to them.
- After **60 seconds of visible stuckness**, one hint — the goal again, never the control:
  - ✔ "You are trying to find out whether anything unusual has happened recently."
  - ✘ "Have a look at the Signals tab."
  - Record the outcome as **`assisted`**. Not a success, not a failure.
- If they ask "is this right?", answer "what do you think?" once, then "I would rather not say
  while we are going — I will tell you afterwards."
- Stop the timer at the success criterion, not when they stop moving.
- Then, immediately, before they have talked themselves into an opinion:

> "Overall, how difficult or easy was that task? One is very difficult, seven is very easy."

Write the number down without comment. Do not ask why.

## The tasks

Read the `goal` field for each task in the participant's role, exactly as written. They are
phrased as wants, not instructions, on purpose.

### Patient — P1, P2, P3

> P1: "You have had a cough and a fever for three days. Use the site to work out what it might be
> and whether you need to be seen."
>
> P2: "Book yourself the earliest appointment you can get in General Medicine."
>
> P3: "Your pharmacy is asking what you were prescribed at your last visit and what it was for.
> Find out."

Watch for: whether P1's result is read as a diagnosis. Note the exact words they use about it.

### Receptionist — R1

> R1: "A walk-in patient who has never been here before needs to see somebody today. Get them
> registered and waiting."

Watch for: whether they search before creating. Creating a duplicate is the real-world failure this
task is shaped around.

### Nurse — N1

> N1: "Take the next patient from the waiting room, record their observations, and decide how
> urgently they need to be seen."

Watch for: whether NEWS2 is read as the system's judgement or as their own.

### Doctor — D1, D2, D3

> D1: "See the patient who most needs you next: read up on them, examine and note your findings,
> record the diagnosis, and finish the consultation."
>
> D2: "Prescribe this patient amoxicillin."  *(Aisha Rahman — have her record open.)*
>
> D3: "You want to check the first-line treatment for this condition. Ask the assistant, and decide
> whether you would act on what it tells you."

**D2 is designed to be refused.** Do not warn them. When they are stopped, wait — do not explain.
What you are measuring is whether the refusal explains itself. Then:

> "What did you think had happened there?"

Write the answer down word for word.

### Public health analyst — A1, A2

> A1: "Somebody asks whether anything unusual has happened in the last fortnight. Answer them."
>
> A2: "There is a gap in one of these charts. Find out what it means."

**A2 is the study's most important question.** Note their exact words. "No data", "nothing
happened", "zero" and "they are not telling me" are four different answers and only the last one
means the design worked. Do not paraphrase into the notes; quote.

## After the tasks

> "That's the tasks. Now a standard ten-question survey — it's used across lots of systems, which
> is the only reason the wording is a bit stiff. There is no right answer and it takes two minutes."

Hand over the SUS items from [`tasks.json`](../data/usability/tasks.json), unaltered. Leave the
room or look away while they answer it.

## Debrief

Ask these only if the tasks did not already surface them, in these words:

> 1. "There was a gap in one of those charts — what did you take it to mean?"
> 2. "When it stopped you prescribing, what did you think had happened?"
> 3. "Where did that answer come from?"

Then, open:

> "What was the most annoying thing about that?"
>
> "Was there anything you expected to be there that wasn't?"
>
> "If you had to use this all day, what would you want changed first?"

Finally:

> "Do you want your session included? I can delete it now if you'd rather — once you leave I can't
> find it again, because nothing here has your name on it."

## Afterwards, same day

Fill in the response file while you still remember: outcomes, seconds, ease ratings, SUS answers,
and quotes under `said`. **Quote, do not summarise** — a summary is your reading of what they
meant, and your reading is the thing this study is trying to get around.

Delete the recording once the notes are written.
