# ICD-10-CM diagnosis codes

The diagnosis code set used for coded diagnoses and the problem list.

**Source:** ICD-10-CM FY2027 code descriptions (effective 1 October 2026), published by the US National Center for Health Statistics (NCHS), CDC: <https://ftp.cdc.gov/pub/Health_Statistics/NCHS/Publications/ICD10CM/2027/>. ICD-10-CM is a work of the US government and is in the public domain.

| File | Contents |
|---|---|
| `icd10cm-2027.csv.gz` | All 98,403 codes from `icd10cm-order-2027.txt`: `code` (with a dot, for example `J45.20`), `billable` (1 for a complete code that can be recorded, 0 for a category heading), `short_description`, `long_description`. 74,879 codes are billable. |
| `common-primary-care.txt` | 80 common primary-care codes that rank first in search. The importer rejects the list if any code is missing from the release or is not billable. |

`python -m scripts.import_icd10` loads the file. It is idempotent: it inserts new codes and updates changed descriptions, and never deletes a code, because recorded diagnoses refer to them.

To move to a new release, convert the NCHS order file the same way (fixed-width columns: code 7–13, billable flag 15, short description 17–76, long description from 78; add the dot after the third character), write it with a fixed gzip timestamp so the file is reproducible, and update `ICD10_RELEASE` and `ICD10_DATA_PATH`.
