# Formulary and prescribing rules

`formulary.json` is a small, curated, **educational** formulary used by CareSentinel's prescribing checks. It is not exhaustive, it is not a substitute for a national formulary, and it must not be used for real prescribing.

It contains:

- **Drug classes**, each with the severity of a duplicate-therapy alert (two drugs from the class at once, or `null` for no alert), the classes it may cross-react with in allergic patients (for example penicillins and cephalosporins), and `allergy_class`: whether an allergy to one member applies to the whole class. Broad groupings such as "antibacterials" set it to false.
- **Drugs**, named by their International Nonproprietary Name (INN) with common alternative names (for example *paracetamol*, also *acetaminophen*). Each lists its classes, a few common products (strength, form, route) and, for some, a caution shown every time it is prescribed.
- **Interaction rules** between drugs or classes. Each has a severity, the effect and advice:
  - `contraindicated`: the prescription is refused.
  - `major`: the prescriber must give a reason to continue.
  - `moderate`: shown for information.

The rules cover well-established interactions found in standard references such as the British National Formulary (Appendix 1) and Stockley's Drug Interactions, and in US prescribing information. This file has no codes from licensed terminologies: drug codes are CareSentinel's own slugs. Mapping them to RxNorm or dm+d is future work.

## Changing it

The file is validated when the API starts and in the test suite. Every class must exist; selectors must name a known `drug:` or `class:`; codes and names must be unique. Increase `version` for any clinical change. Each prescription records the version that checked it.
