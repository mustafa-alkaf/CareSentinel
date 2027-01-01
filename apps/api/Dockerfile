# Build context: repository root (the API image also needs the datasets in data/).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    SYMPTOM_DATA_DIR=/opt/caresentinel/data/symptom-disease \
    BASELINE_MODEL_PATH=/opt/caresentinel/models/baseline-svc.pkl \
    ICD10_DATA_PATH=/opt/caresentinel/data/icd10cm/icd10cm-2027.csv.gz \
    ICD10_COMMON_CODES_PATH=/opt/caresentinel/data/icd10cm/common-primary-care.txt \
    FORMULARY_PATH=/opt/caresentinel/data/formulary/formulary.json \
    LAB_CATALOGUE_PATH=/opt/caresentinel/data/labs/catalogue.json \
    RED_FLAG_RULES_PATH=/opt/caresentinel/data/triage/red-flags.yaml \
    CONDITION_URGENCY_PATH=/opt/caresentinel/data/triage/condition-urgency.yaml \
    VIGNETTES_PATH=/opt/caresentinel/data/vignettes/vignettes.yaml \
    SYNDROME_DEFINITIONS_PATH=/opt/caresentinel/data/surveillance/syndromes.yaml

RUN groupadd --system app && useradd --system --gid app --home-dir /app app
WORKDIR /app

COPY apps/api/pyproject.toml apps/api/README.md ./
COPY apps/api/app ./app
COPY apps/api/scripts ./scripts
COPY apps/api/alembic ./alembic
COPY apps/api/alembic.ini ./
RUN python -m pip install .

COPY data/symptom-disease /opt/caresentinel/data/symptom-disease
COPY data/icd10cm /opt/caresentinel/data/icd10cm
COPY data/formulary /opt/caresentinel/data/formulary
COPY data/labs /opt/caresentinel/data/labs
COPY data/triage /opt/caresentinel/data/triage
COPY data/vignettes /opt/caresentinel/data/vignettes
COPY data/surveillance /opt/caresentinel/data/surveillance
# The baseline model is trained from the dataset at build time, never copied in.
RUN python -m scripts.train_baseline
# Fail the build if the clinical data files are missing or invalid.
RUN python -c "from app.services.formulary import get_formulary; from app.services.lab_catalogue import get_catalogue; from app.services.triage_rules import get_ruleset; from app.services.condition_urgency import get_urgency_map; from app.services.syndromes import get_syndromes; print(get_formulary().version, get_catalogue().version, get_ruleset().version, get_urgency_map().version, get_syndromes().version)"
COPY --chmod=755 apps/api/docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

USER app
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=4)"
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
