# Laboratory catalogue

`catalogue.json` is a small, curated, **educational** catalogue of common primary-care laboratory panels, used by CareSentinel's lab ordering and result flagging.

Each panel has a code, a name, the specimen, and its analytes. Each analyte has a unit, how many decimals to show, reference ranges, and optional critical values:

- **Ranges** may depend on sex at birth (`sex`) or on a minimum age (`min_age`). The most specific matching range wins; a range without either is the fallback. A range may be open-ended (`low` only, or `high` only), as for estimated GFR.
- **Critical values** (`critical_low`, `critical_high`) mark results that need to be acted on at once. They are flagged more strongly than an ordinary high or low result.
- **Notes** are shown with the result, for the cases where a bare range would mislead (HbA1c thresholds, fasting versus random glucose, INR on warfarin).

## What this is not

Reference ranges differ between laboratories, with age, in pregnancy and between methods. The values here are typical adult ranges for teaching only.

Test codes are CareSentinel's own slugs. Mapping them to **LOINC** would need the LOINC release file and its licence terms, and is future work: no LOINC code is written here from memory, because a wrong code is worse than none.

## Changing it

The catalogue is validated when the API starts and in the test suite: codes must be unique, every analyte needs a unit and at least one range, and critical values must sit outside the reference range. Increase `version` for any clinical change; each result records the catalogue version and the range it was flagged against.
