# Recorded experiment results

Each file here is the output of one command, committed so that a result in the thesis can be
traced to the run that produced it and a change in the numbers shows up as a diff.

| File | Produced by | Written up in |
|---|---|---|
| [symptom-model.json](symptom-model.json) | `make train` (`python -m scripts.train_symptom_model --report …`) | [../symptom-model.md](../symptom-model.md) |
| [e1-triage.json](e1-triage.json) | `make evaluate` (`python -m scripts.evaluate_triage --report …`) | [../e1-triage.md](../e1-triage.md) |
| [e2-grounding.json](e2-grounding.json) | `make ground` (`python -m scripts.evaluate_grounding --report …`) | [../e2-grounding.md](../e2-grounding.md) |
| [dataset-advice-audit.json](dataset-advice-audit.json) | `python -m scripts.audit_dataset_advice --report …` | [../knowledge-corpus.md](../knowledge-corpus.md) |
| [e3-detection.json](e3-detection.json) | `make detect-evaluate` (`python -m scripts.evaluate_detection --report …`) | [../e3-detection.md](../e3-detection.md) |
| [e4-load.json](e4-load.json) | `make load` (`./scripts/run-load.sh`) | [../e4-load.md](../e4-load.md) |
| [e4-load-busy.json](e4-load-busy.json) | `./scripts/run-load.sh --concurrency 40 --seconds 30 --report …` | [../e4-load.md](../e4-load.md) |
| *(not yet run)* | `make usability` (`python -m scripts.score_usability --report …`) | [../e5-usability.md](../e5-usability.md) |
| [e6-conditions.json](e6-conditions.json) | `make conditions-evaluate` (`python -m scripts.evaluate_condition_kb --split test …`) | [../e6-conditions.md](../e6-conditions.md) |
| [e6-conditions-sweep.json](e6-conditions-sweep.json) | `make conditions-sweep` (`… --split validate --sweep`) | [../e6-conditions.md](../e6-conditions.md) |

The E6 runs are on **synthetic patients from the same simulator that supplied the knowledge
base's priors and most of its likelihoods**, so they measure self-consistency on a genuinely
held-out sample rather than external validity, and they say nothing at all about the 41 conditions
that came from the profile-based source — those patients do not exist in DDXPlus. The sweep is run
on the validation split and the test split is run once, with the setting the sweep chose; the
script refuses `--sweep --split test` for that reason.

The recorded E2 run has **no language model behind its grounding half**: none is installed on
this machine, so those figures describe the offline template, and the file says so in
`grounding_is_not_a_model`. Its retrieval half is a real result — retrieval works without a
model — and is reported with the embedding that produced it. Re-run it with a model installed
to get a grounding result worth reporting.

The dataset audit is not a model run: it is a check on the source data, and it reports where each
marker therapy was found rather than a metric. It is committed here because the knowledge corpus
excludes a whole column of the dataset on the strength of it.

Every model report records the SHA-256 of the dataset it used, the SHA-256 of the artifact it produced,
the seed, and the full protocol, so a run can be repeated and compared.

Two caveats on re-running:

- The numbers are deterministic for a given machine, but scikit-learn does not promise
  bit-identical fits across platforms and BLAS builds. Expect the last decimal place to move on a
  different machine; anything larger is worth investigating.
- CI runs the pipeline on every push to check that it works end to end, with one repeat instead of
  five. It does not assert these numbers, for the reason above.

The two E4 files are the exception to "deterministic for a given machine": they are timings, and a
timing is a property of the machine, the database and everything else running on it. They were
recorded on an Apple M3 with 16 GB against a temporary SQLite database, with the API, the database
and the load generator all on that one machine. The comparison *between* endpoints is what the
experiment is for and survives a change of machine; the absolute milliseconds do not.

There is no `e5-usability.json` here, because the study has not been run: it needs participants, and
`scripts/score_usability.py` exits non-zero rather than produce a report without them. The protocol,
the tasks and the instruments are written and committed, which is the part that has to exist *before*
the study rather than after it.
