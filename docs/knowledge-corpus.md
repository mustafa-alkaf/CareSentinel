# The knowledge corpus

The assistant has to answer from something, and that something has to be checkable. CareSentinel's
corpus is not scraped text: it is assembled from the reference data the clinic already runs on, so
every passage names the file, the version and the entry it came from, and a reviewer can open that
entry and judge whether the answer was fair to it.

Assembled by [`app/knowledge/corpus.py`](../apps/api/app/knowledge/corpus.py) and searched through
[`app/knowledge/index.py`](../apps/api/app/knowledge/index.py). This page describes what the corpus
holds, how it was decided, and how a passage is found.

## What is in it

286 passages, version `2026.12+85580b96`:

| Kind | Passages | From | Example question it answers |
|---|---:|---|---|
| `red_flag_rule` | 47 | `data/triage/red-flags.yaml` | "When does the system call something an emergency?" |
| `drug` | 66 | `data/formulary/formulary.json` | "What strengths of amoxicillin can I prescribe?" |
| `drug_class` | 48 | the same file | "What does a penicillin allergy rule out?" |
| `interaction` | 33 | the same file | "Why was that prescription refused?" |
| `lab_panel` | 9 | `data/labs/catalogue.json` | "What is the reference range for haemoglobin?" |
| `condition` | 41 | `data/symptom-disease/*.csv` | "What is chronic cholestasis?" |
| `urgency` | 41 | `data/triage/condition-urgency.yaml` | "How soon should this be seen?" |
| `scoring` | 1 | `app/services/news2.py` | "What does a NEWS2 of 7 mean?" |

A passage is a whole entry, not a slice of text. A drug, a rule, a panel and a condition are each
short enough to stand alone, and keeping them whole means a citation points at something a person
can look up rather than at "chunk 14". Anything over 1,600 characters would be split on paragraph
boundaries; nothing currently is.

Each passage carries:

- a **reference** — `drug:ciprofloxacin` — which is what an answer cites;
- a **citation** — "Ciprofloxacin — data/formulary/formulary.json (2026.12)" — which is what a
  reader is shown;
- an **origin**, where the passage rests on published guidance: 89 of the 286 name one, the rest
  being the clinic's own reference data, which is its own authority for questions about the clinic.

The corpus version is the component versions plus a hash of every passage, so a rebuild that
changed nothing produces the same version, and a rebuild that changed one word does not.

## What it is not

It holds the clinic's reference data and simplified teaching summaries of public guidance. It does
not hold the guidance itself, and **no passage is a quotation**. Where a passage rests on published
guidance it names it, and an answer built on it has to carry that name too, so nobody mistakes the
summary for the source.

It is also small. 286 passages is a corpus for a clinic's own rules, not a medical library, and the
grounding experiment reports what questions it cannot answer rather than hiding them.

## The dataset defect that shaped it

The public symptom-disease dataset ships four advice tables beside its symptom matrix: precautions,
medications, diets and lifestyle suggestions. The original application displayed all four to the
user beside a predicted condition. Before reusing any of it, each column was audited —
`python -m scripts.audit_dataset_advice`, recorded in
[experiments/dataset-advice-audit.json](experiments/dataset-advice-audit.json).

**`medications.csv` is shifted by one row across a band of thirteen conditions.** Each row's
medication list belongs to the row below it.

The test needs no clinical judgement: for eleven conditions there is a therapy that belongs to that
condition and to nothing else in the list. Where each marker actually sits answers for itself.

| Marker therapy | Belongs to | Filed under | Offset |
|---|---|---|---:|
| antiretroviral drugs | AIDS | AIDS | 0 |
| metformin | Diabetes | Diabetes | 0 |
| antimalarial drugs | Malaria | Malaria | 0 |
| isoniazid | Tuberculosis | Alcoholic hepatitis | −1 |
| thrombolytic drugs | Heart attack | Dimorphic hemmorhoids (piles) | −1 |
| compression stockings | Varicose veins | **Heart attack** | −1 |
| levothyroxine | Hypothyroidism | Varicose veins | −1 |
| glucagon | Hypoglycemia | Hyperthyroidism | −1 |
| canalith repositioning | (vertigo) Paroxysmal Positional Vertigo | Arthritis | −1 |
| isotretinoin | Acne | (vertigo) Paroxysmal Positional Vertigo | −1 |
| phenazopyridine | Urinary tract infection | Urinary tract infection | 0 |

Seven of the eleven decisive markers are misplaced, every one of them by exactly −1, over the band
from *Alcoholic hepatitis* to *(vertigo) Paroxysmal Positional Vertigo*. That consistency is what
makes it a shift rather than noise.

The consequence is not academic. In the dataset as published:

- **Heart attack** is listed with *compression stockings, exercise, elevating the legs,
  sclerotherapy and laser treatments* — the treatment for varicose veins.
- **Vertigo** is listed with *topical treatments, hormonal treatments and isotretinoin* — the
  treatment for acne.
- **Hypoglycaemia** is listed with *pain relievers, hot and cold packs and joint protection* —
  the treatment for osteoarthritis.

A symptom checker that predicted a heart attack and then advised compression stockings would be
doing real harm, and the legacy application displayed exactly that column.

So the corpus **excludes the medication column entirely**. Medicine information comes from the
curated formulary, which is the only place CareSentinel lets a medicine be named, and which is
already the authority for its prescribing checks. Every condition passage says so in its own text.

The audit clears the other columns it can check. All eleven decisive diet markers sit under the
right condition — the diet lists name themselves ("Heart-Healthy Diet", "Vertigo Diet"), which makes
them checkable without any outside knowledge. A marker found in two rows, such as "Heart-Healthy
Diet", is reported as *ambiguous* rather than counted either way. The precaution and lifestyle
columns cannot be checked this way: "consult doctor", "rest", "follow up" and "stay hydrated" fit
every row equally, which is its own kind of finding, and why those columns are kept but labelled as
general information rather than advice.

## How a passage is found

Search is **hybrid**: a cosine over the embeddings and Okapi BM25 over the words, combined by
reciprocal rank fusion. Half the questions asked of this corpus are names — `ciprofloxacin`,
`NEWS2`, `potassium` — and an entry is not similar to its own name, it *is* its name, which is the
case an embedding model handles worst and a lexical index handles best. [ADR
0015](adr/0015-retrieval-is-hybrid-and-exact.md) records the whole decision, including why the
ranking runs in the application on both database engines and why no approximate index is built.

Three things the search reports, because an answer built on it has to be able to repeat them:

- **Which embedding model found the passages.** With no model installed the vector half is hashed
  word counts, which cannot connect "my chest feels tight" to a passage about chest pain. Such an
  index is stored under the name `stub`, contributes no candidates of its own, and every result
  says so. Install a model and a real index is built beside it, under its own name.
- **Both scores, separately.** A passage found by its name and a passage found by its meaning are
  different kinds of match, and a clinician can see which happened.
- **Nothing, when there is nothing.** A query the corpus cannot answer returns no passages rather
  than the nearest of 286 unrelated ones. That is what lets the assistant say it does not know, and
  it is the answer no guardrail further down can recover if retrieval never gives it.

Two observed failures shaped the ranking, both fixed and both covered by a test. Plain BM25 ranked
two drug classes that *mention* ciprofloxacin above ciprofloxacin's own monograph, so a word in a
passage's title now counts three times. It also put the glucose panel above the panel that actually
reports potassium, on the strength of "reference" and "range" alone, so a passage matching more of
the query's distinct words is now preferred over one matching fewer of them more often.

Two further failures were in the corpus rather than the search. Interaction rules are written
between drug *classes* — one rule covers every anticoagulant against every NSAID — so the rule that
answers "warfarin and ibuprofen together" named neither drug and could not be found by either;
class sides are now expanded into the medicines they cover. And a rule written between two named
drugs was *titled* with their internal codes: 22 of the 33 interaction passages read "Interaction:
drug:simvastatin with drug:clarithromycin", because a drug was looked up by the whole `drug:<code>`
string and the lookup fell back to printing it. A test now asserts that no passage shows an
internal code anywhere in its text.

What [E2](e2-grounding.md) measures, and what it does not, is written up separately. One of its
findings belongs here: a laboratory panel passage records what the panel *measures* and never what
it is *for*, because [the catalogue](../data/labs/catalogue.json) has no field for it, so "which
test shows inflammation?" cannot match the CRP entry by any word in it. That is deliberately not
patched — adding those words because two evaluation questions need them would fit the corpus to its
own benchmark — and an `indication` field is recorded as future work instead.

## Rebuilding it

```bash
make knowledge          # embed the corpus into the database
make knowledge-check    # has the reference data changed since the index was built?
make audit-data         # re-run the dataset audit below
```

`make knowledge` is idempotent: an unchanged corpus under an unchanged model embeds nothing and
writes nothing. Each build registers the corpus in `dataset_versions` with its checksum and the
version of every file behind it, the way a trained model is registered — so an answer can be traced
to the exact corpus it came from, and `/assistant/status` can say whether the stored index is still
current.

Assembly is deterministic: no clock, no randomness, and the same inputs give the same version, so
the corpus a result was produced from can always be rebuilt.
