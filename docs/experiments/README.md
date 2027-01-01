# Recorded experiment results

Each file here is the output of one command, committed so that a result in the thesis can be
traced to the run that produced it and a change in the numbers shows up as a diff.

| File | Produced by | Written up in |
|---|---|---|
| [symptom-model.json](symptom-model.json) | `make train` (`python -m scripts.train_symptom_model --report …`) | [../symptom-model.md](../symptom-model.md) |
| [e1-triage.json](e1-triage.json) | `make evaluate` (`python -m scripts.evaluate_triage --report …`) | [../e1-triage.md](../e1-triage.md) |
| [dataset-advice-audit.json](dataset-advice-audit.json) | `python -m scripts.audit_dataset_advice --report …` | [../knowledge-corpus.md](../knowledge-corpus.md) |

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
