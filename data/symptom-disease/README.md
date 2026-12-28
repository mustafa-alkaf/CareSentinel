# Symptom-disease dataset

Public, synthetic dataset used to seed the clinical knowledge catalogue and to train the baseline model ([docs/baseline-model.md](../../docs/baseline-model.md)).

**Source:** the "Medicine Recommendation System Dataset" by Noor Saeed, published on Kaggle. Check the dataset's Kaggle page for its license before redistributing it outside this repository.

| File | Contents |
|---|---|
| `Training.csv` | 4,920 rows (304 distinct): 132 binary symptom columns and a `prognosis` label (41 diseases) |
| `Symptom-severity.csv` | A severity weight for each symptom |
| `description.csv` | A short description of each disease |
| `precautions_df.csv` | Up to four precautions for each disease |
| `medications.csv` | Medication names for each disease (reference text only; never shown as advice) |
| `diets.csv` | Diet suggestions for each disease |
| `workout_df.csv` | Lifestyle suggestions for each disease |
| `symtoms_df.csv` | Symptom lists for each disease (file name as published) |

The files are stored byte for byte (`.gitattributes` disables line-ending conversion), so their checksums are the same on every machine. Do not edit them by hand: corrections belong in the importer (for example, the `Peptic ulcer diseae` alias).

The data is synthetic and not clinically validated.
