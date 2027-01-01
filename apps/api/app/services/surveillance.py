"""Turning a visit or a triage into counts that cannot be read back as a person.

The de-identification happens *here*, where the event is made, and not in a view over the record:
what is written to `surveillance_events` is already a band, a district and a syndrome, so there is
no version of this data with somebody's address in it to leak, to export by mistake, or to have to
protect (ADR 0019).

Two things are counted, and the difference between them is the point of the whole pillar:

* a **triage**, recorded when somebody answers the interview, days before anybody sees them, and
* an **encounter**, recorded when a doctor finishes and codes a visit.

The first moves early and is noisy; the second is late and certain. A detection algorithm run on
the first is the early-warning system; run on the second it is a confirmation.
"""

import hashlib
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.assessment import UrgencyLevel
from app.models.clinical import Diagnosis, Encounter
from app.models.identity import PatientProfile
from app.models.surveillance import ALL_PRESENTATIONS, EventSource, SurveillanceEvent
from app.services.syndromes import UNKNOWN, SyndromeCatalogue, get_syndromes

#: What `sex_at_birth` is reported as. Anything else recorded in the clinic becomes `other`, which
#: is a count, not a description of anybody.
SEXES = ("female", "male")


@dataclass(frozen=True, slots=True)
class Counted:
    """One presentation, already de-identified, and the syndromes it was counted under."""

    occurred_on: date
    source: EventSource
    source_digest: str
    syndromes: tuple[str, ...]
    age_band: str
    district: str
    sex: str
    urgency: UrgencyLevel | None
    definitions_version: str

    @property
    def rows(self) -> tuple[str, ...]:
        """Every syndrome a row is written for, the denominator included."""
        return (ALL_PRESENTATIONS, *self.syndromes)


def digest(kind: str, identifier: uuid.UUID | str) -> str:
    """A keyed, one-way digest of the thing counted.

    It exists so that closing the same visit twice counts it once. It is not an identifier and it
    is not reversible: the key is the application secret, and there is nothing in this schema to
    join the result to. A holder of the secret could test a *known* visit id against the table,
    which is why the id never leaves the clinical record either.
    """
    secret = get_settings().SURVEILLANCE_DIGEST_KEY.encode()
    return hashlib.blake2b(f"{kind}:{identifier}".encode(), key=secret, digest_size=32).hexdigest()


def count_encounter(
    db: Session,
    encounter: Encounter,
    *,
    on: date,
    catalogue: SyndromeCatalogue | None = None,
) -> Counted:
    """A finished visit, as counts. Reads the record; writes nothing that points back to it."""
    catalogue = catalogue or get_syndromes()
    patient = db.get(PatientProfile, encounter.patient_id)
    codes = db.scalars(select(Diagnosis.code).where(Diagnosis.encounter_id == encounter.id)).all()
    return Counted(
        occurred_on=on,
        source=EventSource.ENCOUNTER,
        source_digest=digest("encounter", encounter.id),
        syndromes=catalogue.of_codes(code for code in codes if code),
        age_band=catalogue.band(_age(patient, on)),
        district=catalogue.privacy.district(
            patient.postal_code if patient else None, patient.city if patient else None
        ),
        sex=_sex(patient.sex_at_birth if patient else None),
        urgency=None,
        definitions_version=catalogue.version,
    )


def count_triage(
    *,
    assessment_id: uuid.UUID,
    symptoms: Iterable[str],
    urgency: UrgencyLevel,
    on: date,
    age_years: int | None = None,
    catalogue: SyndromeCatalogue | None = None,
) -> Counted:
    """A triage interview, as counts.

    An interview is anonymous — nobody has been identified yet, and the only thing known about
    the person is what they typed. District and sex are therefore `unknown` rather than guessed,
    which is also why the early signal is a time series and never a map.
    """
    catalogue = catalogue or get_syndromes()
    return Counted(
        occurred_on=on,
        source=EventSource.TRIAGE,
        source_digest=digest("triage", assessment_id),
        syndromes=catalogue.of_symptoms(set(symptoms)),
        age_band=catalogue.band(age_years),
        district=UNKNOWN,
        sex=UNKNOWN,
        urgency=urgency,
        definitions_version=catalogue.version,
    )


def store(db: Session, counted: Counted) -> int:
    """Write the rows for one presentation, skipping any that are already there.

    Returns how many rows were added. Counting the same visit again adds nothing: the digest and
    the syndrome are unique together, and a closed visit that is closed again is one visit.
    """
    already = set(
        db.scalars(
            select(SurveillanceEvent.syndrome).where(SurveillanceEvent.source_digest == counted.source_digest)
        ).all()
    )
    written = 0
    for syndrome in counted.rows:
        if syndrome in already:
            continue
        db.add(
            SurveillanceEvent(
                occurred_on=counted.occurred_on,
                source=counted.source,
                source_digest=counted.source_digest,
                syndrome=syndrome,
                age_band=counted.age_band,
                district=counted.district,
                sex=counted.sex,
                urgency=counted.urgency.value if counted.urgency else None,
                definitions_version=counted.definitions_version,
            )
        )
        written += 1
    if written:
        db.flush()
    return written


def _age(patient: PatientProfile | None, on: date) -> int | None:
    """Whole years at the time of the presentation, from a date of birth that is not stored here."""
    if patient is None or patient.date_of_birth is None:
        return None
    birth = patient.date_of_birth
    years = on.year - birth.year - ((on.month, on.day) < (birth.month, birth.day))
    return years if years >= 0 else None


def _sex(recorded: str | None) -> str:
    if not recorded:
        return UNKNOWN
    value = recorded.strip().lower()
    return value if value in SEXES else "other"
