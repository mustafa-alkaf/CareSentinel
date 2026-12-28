"""National Early Warning Score 2 (Royal College of Physicians, 2017), SpO2 scale 1.

NEWS2 is validated for adults (16 and over) and is not used in pregnancy. Scale 2 (for patients
with confirmed hypercapnic respiratory failure) needs a clinician's decision and is not applied
automatically. A score is only produced when all seven parameters are present.
"""

from dataclasses import dataclass

from app.models.clinical import Consciousness, News2Risk

MINIMUM_AGE = 16


@dataclass(frozen=True)
class News2Input:
    respiratory_rate: int | None
    spo2: int | None
    on_supplemental_oxygen: bool | None
    systolic_bp: int | None
    heart_rate: int | None
    consciousness: Consciousness | None
    temperature_c: float | None


@dataclass(frozen=True)
class News2Result:
    score: int | None
    risk: News2Risk | None
    note: str | None
    parameters: dict[str, int]


def _respiratory_rate(value: int) -> int:
    if value <= 8:
        return 3
    if value <= 11:
        return 1
    if value <= 20:
        return 0
    if value <= 24:
        return 2
    return 3


def _spo2_scale_1(value: int) -> int:
    if value <= 91:
        return 3
    if value <= 93:
        return 2
    if value <= 95:
        return 1
    return 0


def _systolic(value: int) -> int:
    if value <= 90:
        return 3
    if value <= 100:
        return 2
    if value <= 110:
        return 1
    if value <= 219:
        return 0
    return 3


def _pulse(value: int) -> int:
    if value <= 40:
        return 3
    if value <= 50:
        return 1
    if value <= 90:
        return 0
    if value <= 110:
        return 1
    if value <= 130:
        return 2
    return 3


def _temperature(value: float) -> int:
    value = round(value, 1)  # the chart's bands are defined to one decimal place
    if value <= 35.0:
        return 3
    if value <= 36.0:
        return 1
    if value <= 38.0:
        return 0
    if value <= 39.0:
        return 1
    return 2


def calculate(vitals: News2Input, age_years: int | None) -> News2Result:
    if age_years is not None and age_years < MINIMUM_AGE:
        return News2Result(None, None, "NEWS2 is not used for patients under 16", {})
    values = (
        vitals.respiratory_rate,
        vitals.spo2,
        vitals.on_supplemental_oxygen,
        vitals.systolic_bp,
        vitals.heart_rate,
        vitals.consciousness,
        vitals.temperature_c,
    )
    if any(value is None for value in values):
        return News2Result(None, None, "NEWS2 needs all seven observations", {})
    assert vitals.respiratory_rate is not None and vitals.spo2 is not None
    assert vitals.systolic_bp is not None and vitals.heart_rate is not None
    assert vitals.temperature_c is not None and vitals.consciousness is not None
    parameters = {
        "respiratory_rate": _respiratory_rate(vitals.respiratory_rate),
        "spo2": _spo2_scale_1(vitals.spo2),
        "supplemental_oxygen": 2 if vitals.on_supplemental_oxygen else 0,
        "systolic_bp": _systolic(vitals.systolic_bp),
        "heart_rate": _pulse(vitals.heart_rate),
        "consciousness": 0 if vitals.consciousness == Consciousness.ALERT else 3,
        "temperature": _temperature(vitals.temperature_c),
    }
    score = sum(parameters.values())
    if score >= 7:
        risk = News2Risk.HIGH
    elif score >= 5:
        risk = News2Risk.MEDIUM
    elif 3 in parameters.values():
        risk = News2Risk.LOW_MEDIUM
    else:
        risk = News2Risk.LOW
    return News2Result(score, risk, None, parameters)
