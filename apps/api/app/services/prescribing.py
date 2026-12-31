"""Prescribing with safety checks: allergies, interactions, duplicate therapy and drug cautions.

The checks run on the server every time a prescription is written; the separate "check" call
only previews them. A contraindicated alert refuses the prescription, a major one needs a reason,
and a moderate one is for information. All alerts are stored with the prescription.
"""

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.time import utc_now
from app.models.clinical import Allergy, AllergyCategory, AllergySeverity, Encounter
from app.models.medication import (
    AlertKind,
    AlertSeverity,
    Prescription,
    PrescriptionAlert,
    PrescriptionStatus,
)
from app.schemas.medication import (
    PrescriptionCreate,
    PrescriptionDisplayStatus,
    PrescriptionDraft,
    PrescriptionUpdate,
)
from app.services import clinical
from app.services.formulary import Drug, Formulary, FormularyError, Product
from app.services.scheduling import local_date

SEVERITY_ORDER = {AlertSeverity.CONTRAINDICATED: 0, AlertSeverity.MAJOR: 1, AlertSeverity.MODERATE: 2}
MINIMUM_OVERRIDE_REASON = 10


@dataclass
class Alert:
    kind: AlertKind
    severity: AlertSeverity
    rule: str
    message: str
    advice: str | None = None
    related_prescription_id: uuid.UUID | None = None
    related_allergy_id: uuid.UUID | None = None


@dataclass
class CheckResult:
    drug: Drug
    product: Product
    alerts: list[Alert] = field(default_factory=list)

    @property
    def blocked(self) -> bool:
        return any(a.severity == AlertSeverity.CONTRAINDICATED for a in self.alerts)

    @property
    def override_required(self) -> bool:
        return not self.blocked and any(a.severity == AlertSeverity.MAJOR for a in self.alerts)


class PrescribingBlocked(clinical.ClinicalError):
    pass


def current_prescriptions(db: Session, patient_id: uuid.UUID, on: date) -> list[Prescription]:
    """Active prescriptions that have not run out by `on`."""
    return list(
        db.scalars(
            select(Prescription)
            .where(
                Prescription.patient_id == patient_id,
                Prescription.status == PrescriptionStatus.ACTIVE,
                or_(Prescription.end_on.is_(None), Prescription.end_on >= on),
            )
            .order_by(Prescription.issued_at)
        )
    )


def display_status(prescription: Prescription, today: date) -> PrescriptionDisplayStatus:
    if prescription.status == PrescriptionStatus.STOPPED:
        return "stopped"
    if prescription.status == PrescriptionStatus.ENTERED_IN_ERROR:
        return "entered_in_error"
    return "completed" if prescription.end_on and prescription.end_on < today else "active"


def _medication_allergies(db: Session, patient_id: uuid.UUID) -> list[Allergy]:
    return [a for a in clinical.active_allergies(db, patient_id) if a.category == AllergyCategory.MEDICATION]


def _allergy_alert(formulary: Formulary, drug: Drug, allergy: Allergy) -> Alert | None:
    drug_code, class_code = allergy.drug_code, allergy.drug_class
    if drug_code is None and class_code is None:
        drug_code, class_code = formulary.resolve_substance(allergy.substance)
    reaction = f" ({allergy.reaction})" if allergy.reaction else ""
    severe = allergy.severity == AllergySeverity.SEVERE
    if drug_code is None and class_code is None:
        return Alert(
            AlertKind.ALLERGY,
            AlertSeverity.MODERATE,
            "allergy-unchecked",
            f"Recorded allergy to {allergy.substance}{reaction} could not be checked automatically.",
            "Check this allergy against the prescription yourself.",
            related_allergy_id=allergy.id,
        )
    allergen_classes: set[str] = set()
    if drug_code is not None and drug_code in formulary.drugs:
        allergen_classes = formulary.drugs[drug_code].allergy_classes(formulary)
    if class_code is not None and class_code in formulary.classes:
        allergen_classes.add(class_code)
    drug_classes = drug.allergy_classes(formulary)
    same = drug_code == drug.code or bool(allergen_classes & drug_classes)
    cross = any(c in formulary.classes[a].cross_reactive for a in allergen_classes for c in drug_classes)
    if same:
        return Alert(
            AlertKind.ALLERGY,
            AlertSeverity.CONTRAINDICATED if severe else AlertSeverity.MAJOR,
            "allergy-same-drug" if drug_code == drug.code else "allergy-same-class",
            f"{drug.name}: the patient has a recorded allergy to {allergy.substance}{reaction}.",
            "If the allergy record is wrong, update it first."
            if severe
            else "Prescribe only if the reaction is known to be an intolerance, not an allergy.",
            related_allergy_id=allergy.id,
        )
    if cross:
        return Alert(
            AlertKind.ALLERGY,
            AlertSeverity.MAJOR if severe else AlertSeverity.MODERATE,
            "allergy-cross-reactive",
            f"{drug.name} may cross-react with the recorded allergy to {allergy.substance}{reaction}.",
            "Cross-reactivity is uncommon but possible; avoid after a severe or immediate reaction.",
            related_allergy_id=allergy.id,
        )
    return None


def _duplicate_alert(formulary: Formulary, drug: Drug, current: Prescription, other: Drug) -> Alert | None:
    since = f" (prescribed {current.start_on.isoformat()})"
    if other.code == drug.code:
        return Alert(
            AlertKind.DUPLICATE,
            AlertSeverity.MAJOR,
            "duplicate-drug",
            f"{drug.name} is already prescribed{since}.",
            "Stop the current prescription first if this replaces it.",
            related_prescription_id=current.id,
        )
    shared = [
        (severity, formulary.classes[c])
        for c in set(drug.classes) & set(other.classes)
        if (severity := formulary.classes[c].duplicate_severity) is not None
    ]
    if not shared:
        return None
    severity, worst = min(shared, key=lambda item: SEVERITY_ORDER[item[0]])
    return Alert(
        AlertKind.DUPLICATE,
        severity,
        "duplicate-class",
        f"{drug.name} and the current {other.name}{since} are both {worst.name.lower()}.",
        "Check that both are intended.",
        related_prescription_id=current.id,
    )


def check(db: Session, formulary: Formulary, patient_id: uuid.UUID, draft: PrescriptionDraft) -> CheckResult:
    try:
        drug = formulary.drug(draft.drug_code)
    except FormularyError as exc:
        raise clinical.ClinicalError(str(exc)) from exc
    product = next((p for p in drug.products if (p.strength, p.form) == (draft.strength, draft.form)), None)
    if product is None:
        raise clinical.ClinicalError(f"{drug.name} is not available as {draft.strength} {draft.form}")
    result = CheckResult(drug=drug, product=product)
    for allergy in _medication_allergies(db, patient_id):
        if (alert := _allergy_alert(formulary, drug, allergy)) is not None:
            result.alerts.append(alert)
    for current in current_prescriptions(db, patient_id, draft.start_on or local_date(utc_now())):
        other = formulary.drugs.get(current.drug_code)
        if other is None:
            continue
        if (alert := _duplicate_alert(formulary, drug, current, other)) is not None:
            result.alerts.append(alert)
        for rule in formulary.rules:
            if rule.applies(drug, other):
                result.alerts.append(
                    Alert(
                        AlertKind.INTERACTION,
                        rule.severity,
                        rule.id,
                        f"{drug.name} with {other.name}: {rule.effect}",
                        rule.advice,
                        related_prescription_id=current.id,
                    )
                )
    if drug.caution:
        result.alerts.append(Alert(AlertKind.CAUTION, AlertSeverity.MODERATE, "drug-caution", drug.caution))
    result.alerts.sort(key=lambda a: SEVERITY_ORDER[a.severity])
    return result


def prescribe(
    db: Session,
    formulary: Formulary,
    encounter: Encounter,
    payload: PrescriptionCreate,
    user_id: uuid.UUID,
    now: datetime | None = None,
) -> Prescription:
    clinical.require_open(encounter)
    now = now or utc_now()
    start_on = payload.start_on or local_date(now)
    result = check(db, formulary, encounter.patient_id, payload.model_copy(update={"start_on": start_on}))
    if result.blocked:
        reasons = "; ".join(a.message for a in result.alerts if a.severity == AlertSeverity.CONTRAINDICATED)
        raise PrescribingBlocked(f"This prescription is contraindicated: {reasons}")
    reason = (payload.override_reason or "").strip()
    if result.override_required and len(reason) < MINIMUM_OVERRIDE_REASON:
        raise clinical.ClinicalError(
            f"Give a reason of at least {MINIMUM_OVERRIDE_REASON} characters to continue despite the major alerts"
        )
    prescription = Prescription(
        patient_id=encounter.patient_id,
        encounter_id=encounter.id,
        prescriber_user_id=user_id,
        drug_code=result.drug.code,
        drug_name=result.drug.name,
        formulary_version=formulary.version,
        strength=result.product.strength,
        form=result.product.form,
        route=result.product.route,
        dose=payload.dose.strip(),
        frequency=payload.frequency.strip(),
        duration_days=payload.duration_days,
        quantity=payload.quantity,
        instructions=payload.instructions,
        start_on=start_on,
        end_on=start_on + timedelta(days=payload.duration_days - 1) if payload.duration_days else None,
        issued_at=now,
        status=PrescriptionStatus.ACTIVE,
        override_reason=reason if result.override_required else None,
    )
    db.add(prescription)
    db.flush()
    for alert in result.alerts:
        db.add(
            PrescriptionAlert(
                prescription_id=prescription.id,
                kind=alert.kind,
                severity=alert.severity,
                rule=alert.rule,
                message=alert.message,
                advice=alert.advice,
                related_prescription_id=alert.related_prescription_id,
                related_allergy_id=alert.related_allergy_id,
                overridden=alert.severity == AlertSeverity.MAJOR,
            )
        )
    db.flush()
    return prescription


def stop(
    prescription: Prescription, payload: PrescriptionUpdate, user_id: uuid.UUID, now: datetime | None = None
) -> Prescription:
    if prescription.status != PrescriptionStatus.ACTIVE:
        raise clinical.ClinicalError("Only an active prescription can be stopped or marked as entered in error")
    prescription.status = PrescriptionStatus(payload.status)
    prescription.stop_reason = payload.reason.strip()
    prescription.stopped_at = now or utc_now()
    prescription.stopped_by_user_id = user_id
    return prescription


def alerts_for(db: Session, prescription_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[PrescriptionAlert]]:
    grouped: dict[uuid.UUID, list[PrescriptionAlert]] = {pid: [] for pid in prescription_ids}
    if prescription_ids:
        for alert in db.scalars(
            select(PrescriptionAlert).where(PrescriptionAlert.prescription_id.in_(prescription_ids))
        ):
            grouped[alert.prescription_id].append(alert)
    for alerts in grouped.values():
        alerts.sort(key=lambda a: SEVERITY_ORDER[a.severity])
    return grouped
