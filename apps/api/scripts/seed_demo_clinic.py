"""Seed a demonstration clinic: departments, practitioners, schedules, patients, today's queue
and a few weeks of clinical history, including current medicines and laboratory results.

Idempotent: existing records (matched by code, email or MRN) are left alone, today's demo
appointments are created only if the demo doctor has none today, and the history only if the
demo patient has no visits yet. Every person is fictional. Practitioner and patient emails
match the Keycloak demo users, so logins link automatically; the demo doctor and nurse get
user records in advance (claimed at first login) so seeded notes can name their author.

Run after scripts.import_icd10: the clinical history uses ICD-10-CM codes.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.time import utc_now
from app.db.session import SessionLocal
from app.models.clinic import (
    Appointment,
    AppointmentSource,
    AppointmentStatus,
    AppointmentUrgency,
    Department,
    Practitioner,
    PractitionerRole,
    PractitionerSchedule,
)
from app.models.clinical import (
    Allergy,
    AllergyCategory,
    AllergySeverity,
    ClinicalNote,
    ClinicalStatus,
    Consciousness,
    Diagnosis,
    DiagnosisRank,
    Encounter,
    EncounterStatus,
    Icd10Code,
    NoteKind,
    NoteStatus,
    VitalSigns,
)
from app.models.identity import PatientProfile, User
from app.models.labs import LabOrder, LabOrderStatus, LabPriority, LabResult
from app.models.medication import Prescription, PrescriptionStatus
from app.services import news2
from app.services.clinical import age_on
from app.services.formulary import get_formulary
from app.services.lab_catalogue import get_catalogue
from app.services.scheduling import local_date

DEMO_DOMAIN = "caresentinel.local"

DEPARTMENTS = [
    ("GEN", "General Medicine", "Primary care for adults: first point of contact for most symptoms."),
    ("PED", "Paediatrics", "Care for infants, children and adolescents."),
    ("DERM", "Dermatology", "Skin, hair and nail conditions."),
    ("CARD", "Cardiology", "Heart and circulation."),
]

# (department code, role, title, given, family, specialty, email local part, bookable)
PRACTITIONERS = [
    ("GEN", PractitionerRole.DOCTOR, "Dr", "Daniel", "Okafor", "Family medicine", "doctor.demo", True),
    ("GEN", PractitionerRole.NURSE, None, "Priya", "Nair", "Practice nursing", "nurse.demo", False),
    ("PED", PractitionerRole.DOCTOR, "Dr", "Grace", "Lee", "Paediatrics", "grace.lee", True),
    ("DERM", PractitionerRole.DOCTOR, "Dr", "Ana", "Costa", "Dermatology", "ana.costa", True),
    ("CARD", PractitionerRole.DOCTOR, "Dr", "Samuel", "Mensah", "Cardiology", "samuel.mensah", True),
]

# Morning and afternoon clinics, Monday to Friday.
WEEKLY_BLOCKS = [(time(9, 0), time(12, 0)), (time(13, 0), time(17, 0))]
SLOT_MINUTES = 30


@dataclass(frozen=True)
class DemoPatient:
    mrn: str
    given: str
    family: str
    birth: date
    sex: str
    email: str | None = None
    city: str = "Leeds"


PATIENTS = [
    # Linked to the patient.demo login on first sign-in.
    DemoPatient("CS-DEMO-0001", "Aisha", "Rahman", date(1991, 4, 2), "female", f"patient.demo@{DEMO_DOMAIN}"),
    DemoPatient("CS-DEMO-0002", "Tomás", "García", date(1984, 9, 14), "male"),
    DemoPatient("CS-DEMO-0003", "Mei", "Watanabe", date(2015, 2, 27), "female"),
    DemoPatient("CS-DEMO-0004", "Kwame", "Asante", date(1958, 11, 3), "male"),
    DemoPatient("CS-DEMO-0005", "Fatima", "Zahra", date(1999, 6, 21), "female"),
    DemoPatient("CS-DEMO-0006", "Oliver", "Bennett", date(1972, 1, 9), "male"),
    DemoPatient("CS-DEMO-0007", "Sofia", "Rossi", date(1988, 3, 30), "female"),
    DemoPatient("CS-DEMO-0008", "Arjun", "Mehta", date(2008, 7, 18), "male"),
    DemoPatient("CS-DEMO-0009", "Hannah", "Schmidt", date(1965, 12, 5), "female"),
    DemoPatient("CS-DEMO-0010", "Yusuf", "Demir", date(1979, 5, 11), "male"),
    DemoPatient("CS-DEMO-0011", "Chloe", "Martin", date(1995, 10, 2), "female"),
    DemoPatient("CS-DEMO-0012", "Ibrahim", "Bello", date(1947, 8, 24), "male"),
]

# Today's board for the demo doctor: (slot index in the morning clinic, patient MRN, status, urgency, reason)
TODAY = [
    (0, "CS-DEMO-0004", AppointmentStatus.COMPLETED, AppointmentUrgency.ROUTINE, "Blood pressure review"),
    (1, "CS-DEMO-0002", AppointmentStatus.IN_CONSULTATION, AppointmentUrgency.ROUTINE, "Persistent cough"),
    (2, "CS-DEMO-0005", AppointmentStatus.CHECKED_IN, AppointmentUrgency.URGENT, "Fever and rash for three days"),
    (3, "CS-DEMO-0006", AppointmentStatus.CHECKED_IN, AppointmentUrgency.ROUTINE, "Lower back pain"),
    (4, "CS-DEMO-0007", AppointmentStatus.BOOKED, AppointmentUrgency.ROUTINE, "Medication review"),
    (5, "CS-DEMO-0009", AppointmentStatus.BOOKED, AppointmentUrgency.ROUTINE, "Headaches"),
]


# Vital signs: (RR, SpO2, on oxygen, systolic, diastolic, HR, consciousness, temperature)
NORMAL = (15, 98, False, 122, 78, 72, Consciousness.ALERT, 36.7)
TRIAGE_VITALS = {
    "CS-DEMO-0005": (22, 95, False, 104, 66, 118, Consciousness.ALERT, 39.4),  # NEWS2 8: high
    "CS-DEMO-0006": NORMAL,
    "CS-DEMO-0002": (19, 97, False, 128, 82, 84, Consciousness.ALERT, 37.6),
    "CS-DEMO-0004": (14, 97, False, 138, 86, 70, Consciousness.ALERT, 36.6),
}


@dataclass(frozen=True)
class DemoVisit:
    mrn: str
    weeks_ago: int
    complaint: str
    vitals: tuple
    diagnoses: tuple[tuple[str, DiagnosisRank, bool], ...]  # (ICD-10-CM code, rank, chronic)
    note: tuple[str, str, str, str]  # subjective, objective, assessment, plan
    # Long-term medicines started or continued: (formulary drug code, strength, form, dose, frequency)
    medications: tuple[tuple[str, str, str, str, str], ...] = ()
    # Laboratory tests: (panel code, {analyte code: value}, reviewed). Unreviewed results wait
    # on the doctor's worklist, which is what the demo should show.
    labs: tuple[tuple[str, dict[str, float], bool], ...] = ()


HISTORY = [
    DemoVisit(
        "CS-DEMO-0001", 6, "Wheeze and chest tightness",
        (18, 96, False, 118, 74, 88, Consciousness.ALERT, 36.8),
        (("J45.20", DiagnosisRank.PRIMARY, True),),
        ("Wheeze and tight chest on exertion for two weeks, worse in cold air. No night waking.",
         "Mild expiratory wheeze bilaterally. Peak flow 82% of predicted.",
         "Mild intermittent asthma.",
         "Salbutamol inhaler as needed. Inhaler technique checked. Review in 6 weeks or sooner if worse."),
        (("salbutamol", "100 micrograms/dose", "pressurised inhaler", "2 puffs", "when required for wheeze"),),
        (("fbc", {"haemoglobin": 134, "white-cell-count": 8.1, "neutrophils": 4.6, "lymphocytes": 2.4,
                  "platelets": 268, "mean-cell-volume": 88}, True),),
    ),
    DemoVisit(
        "CS-DEMO-0001", 2, "Sore throat and cough",
        (17, 98, False, 116, 72, 86, Consciousness.ALERT, 37.9),
        (("J06.9", DiagnosisRank.PRIMARY, False),),
        ("Sore throat, runny nose and dry cough for four days. Asthma well controlled.",
         "Mild pharyngeal erythema, no exudate. Chest clear.",
         "Viral upper respiratory tract infection.",
         "Fluids, paracetamol. Return if breathing worsens or fever persists beyond five days."),
    ),
    DemoVisit(
        "CS-DEMO-0004", 8, "Raised blood pressure at pharmacy check",
        (14, 97, False, 152, 94, 76, Consciousness.ALERT, 36.5),
        (("I10", DiagnosisRank.PRIMARY, True), ("E11.9", DiagnosisRank.SECONDARY, True)),
        ("Home readings around 150/95. Known type 2 diabetes on metformin. No chest pain.",
         "BP 152/94 on repeat. BMI 29. Feet examined: sensation intact.",
         "Stage 1 hypertension. Type 2 diabetes, stable.",
         "Start amlodipine 5 mg once daily. HbA1c and renal function. Review in 4 weeks."),
        (("metformin", "500 mg", "tablet", "1 tablet", "twice a day with food"),
         ("amlodipine", "5 mg", "tablet", "1 tablet", "once a day")),
        (("hba1c", {"hba1c": 54}, True),
         ("u-and-e", {"sodium": 139, "potassium": 4.4, "urea": 6.1, "creatinine": 96, "egfr": 74}, True)),
    ),
    DemoVisit(
        "CS-DEMO-0009", 5, "Recurrent headaches",
        (14, 99, False, 126, 80, 68, Consciousness.ALERT, 36.6),
        (("G43.909", DiagnosisRank.PRIMARY, True),),
        ("Throbbing one-sided headaches twice a month with nausea and light sensitivity. No red flags.",
         "Neurological examination normal. Fundi normal.",
         "Migraine without red-flag features.",
         "Headache diary. Ibuprofen at onset. Return urgently for sudden severe headache or weakness."),
        (("ibuprofen", "400 mg", "tablet", "1 tablet", "at headache onset, up to three times a day"),),
    ),
    DemoVisit(
        "CS-DEMO-0012", 4, "Palpitations",
        (16, 96, False, 134, 82, 104, Consciousness.ALERT, 36.4),
        (("I48.91", DiagnosisRank.PRIMARY, True), ("I10", DiagnosisRank.SECONDARY, True)),
        ("Intermittent palpitations for a month, mild breathlessness on stairs.",
         "Irregularly irregular pulse 104. ECG: atrial fibrillation, no acute ischaemic changes.",
         "Atrial fibrillation, new diagnosis. Hypertension.",
         "Rate control with bisoprolol. Apixaban started after stroke and bleeding risk discussed. "
         "Echocardiogram requested. Cardiology referral."),
        (("bisoprolol", "2.5 mg", "tablet", "1 tablet", "once a day"),
         ("apixaban", "5 mg", "tablet", "1 tablet", "twice a day")),
        # Nobody has reviewed these: the potassium is critical, so it heads the worklist.
        (("u-and-e", {"sodium": 137, "potassium": 6.8, "urea": 9.4, "creatinine": 142, "egfr": 42}, False),
         ("fbc", {"haemoglobin": 128, "white-cell-count": 7.2, "neutrophils": 4.1, "lymphocytes": 2.0,
                  "platelets": 240, "mean-cell-volume": 91}, True)),
    ),
    DemoVisit(
        "CS-DEMO-0002", 10, "Cholesterol result",
        (15, 98, False, 128, 80, 70, Consciousness.ALERT, 36.6),
        (("E78.5", DiagnosisRank.PRIMARY, True),),
        ("Routine check showed total cholesterol 7.1 mmol/L. Father had a heart attack at 58. Non-smoker.",
         "BP 128/80. BMI 27. No xanthelasma.",
         "Hyperlipidaemia with a raised cardiovascular risk.",
         "Lifestyle advice. Start simvastatin 40 mg at night. Lipids and liver function in 3 months."),
        (("simvastatin", "40 mg", "tablet", "1 tablet", "once a day at night"),),
        (("lipids", {"total-cholesterol": 7.1, "hdl-cholesterol": 1.1, "ldl-cholesterol": 5.0,
                     "triglycerides": 2.2}, True),),
    ),
]  # fmt: skip

# (MRN, substance, reaction, severity), linked to the formulary like allergies recorded in the app.
# The patients in NO_KNOWN_ALLERGIES were asked and have none.
ALLERGIES = [
    ("CS-DEMO-0001", "Penicillin", "Hives", AllergySeverity.MODERATE),
    ("CS-DEMO-0012", "Codeine", "Severe nausea and vomiting", AllergySeverity.MILD),
]
NO_KNOWN_ALLERGIES = ["CS-DEMO-0004", "CS-DEMO-0009"]

STAFF_USERS = [("doctor.demo", "Daniel", "Okafor"), ("nurse.demo", "Priya", "Nair")]


def seed(session: Session, today: date | None = None) -> dict[str, int]:
    counts = {
        "departments": 0,
        "practitioners": 0,
        "schedules": 0,
        "patients": 0,
        "appointments": 0,
        "visits": 0,
    }
    departments = {d.code: d for d in session.scalars(select(Department))}
    for code, name, description in DEPARTMENTS:
        if code not in departments:
            departments[code] = Department(code=code, name=name, description=description, is_active=True)
            session.add(departments[code])
            counts["departments"] += 1
    session.flush()

    practitioners = {p.email: p for p in session.scalars(select(Practitioner))}
    for code, role, title, given, family, specialty, local, bookable in PRACTITIONERS:
        email = f"{local}@{DEMO_DOMAIN}"
        if email in practitioners:
            continue
        practitioner = Practitioner(
            department_id=departments[code].id,
            role=role,
            title=title,
            given_name=given,
            family_name=family,
            specialty=specialty,
            email=email,
            is_active=True,
        )
        session.add(practitioner)
        session.flush()
        practitioners[email] = practitioner
        counts["practitioners"] += 1
        if bookable:
            for weekday in range(5):
                for start, end in WEEKLY_BLOCKS:
                    session.add(
                        PractitionerSchedule(
                            practitioner_id=practitioner.id,
                            weekday=weekday,
                            start_time=start,
                            end_time=end,
                            slot_minutes=SLOT_MINUTES,
                        )
                    )
                    counts["schedules"] += 1

    patients = {p.medical_record_number: p for p in session.scalars(select(PatientProfile))}
    for demo in PATIENTS:
        if demo.mrn in patients:
            continue
        patients[demo.mrn] = PatientProfile(
            medical_record_number=demo.mrn,
            given_name=demo.given,
            family_name=demo.family,
            date_of_birth=demo.birth,
            sex_at_birth=demo.sex,
            email=demo.email,
            city=demo.city,
            country="United Kingdom",
            is_active=True,
        )
        session.add(patients[demo.mrn])
        counts["patients"] += 1
    session.flush()

    staff = _seed_staff_users(session, practitioners)
    doctor = practitioners[f"doctor.demo@{DEMO_DOMAIN}"]
    has_codes = session.get(Icd10Code, "I10") is not None
    counts["appointments"] = _seed_today(session, doctor, patients, today, staff["doctor.demo"], has_codes)
    if has_codes:
        counts["visits"] = _seed_history(session, doctor, patients, today, staff["doctor.demo"], staff["nurse.demo"])
    else:
        print("ICD-10-CM codes are not loaded (run scripts.import_icd10): skipping the clinical history")
    return counts


def _seed_staff_users(session: Session, practitioners: dict[str, Practitioner]) -> dict[str, User]:
    """User records for the demo doctor and nurse, claimed by their first login (same verified email)."""
    users = {}
    for local, given, family in STAFF_USERS:
        email = f"{local}@{DEMO_DOMAIN}"
        user = session.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(email=email, first_name=given, last_name=family, is_active=True, is_verified=True)
            session.add(user)
            session.flush()
        practitioner = practitioners[email]
        if practitioner.user_id is None:
            practitioner.user_id = user.id
        users[local] = user
    return users


def _vitals(patient: PatientProfile, values: tuple, at: datetime, **links) -> VitalSigns:
    rr, spo2, oxygen, systolic, diastolic, hr, consciousness, temperature = values
    score = news2.calculate(
        news2.News2Input(rr, spo2, oxygen, systolic, hr, consciousness, temperature),
        age_on(patient.date_of_birth, at.date()),
    )
    return VitalSigns(
        patient_id=patient.id,
        recorded_at=at,
        respiratory_rate=rr,
        spo2=spo2,
        on_supplemental_oxygen=oxygen,
        systolic_bp=systolic,
        diastolic_bp=diastolic,
        heart_rate=hr,
        consciousness=consciousness,
        temperature_c=temperature,
        news2_score=score.score,
        news2_risk=score.risk,
        news2_note=score.note,
        **links,
    )


def _order_labs(
    session: Session,
    encounter: Encounter,
    patient: PatientProfile,
    panel_code: str,
    values: dict[str, float],
    reviewed: bool,
    visit_start: datetime,
    doctor_user: User,
    nurse_user: User,
) -> None:
    """A test requested during a visit, with results recorded the next morning."""
    catalogue = get_catalogue()
    panel = catalogue.panel(panel_code)
    resulted_at = visit_start + timedelta(days=1)
    lab_order = LabOrder(
        patient_id=patient.id,
        encounter_id=encounter.id,
        ordered_by_user_id=doctor_user.id,
        panel_code=panel.code,
        panel_name=panel.name,
        catalogue_version=catalogue.version,
        priority=LabPriority.ROUTINE,
        status=LabOrderStatus.RESULTED,
        ordered_at=visit_start + timedelta(minutes=19),
        collected_at=visit_start + timedelta(minutes=30),
        resulted_at=resulted_at,
    )
    if reviewed:
        lab_order.reviewed_at = resulted_at + timedelta(hours=4)
        lab_order.reviewed_by_user_id = doctor_user.id
    session.add(lab_order)
    session.flush()
    age_years = age_on(patient.date_of_birth, local_date(resulted_at))
    for analyte_code, value in values.items():
        analyte = panel.analyte(analyte_code)
        flag, reference = analyte.flag(value, patient.sex_at_birth, age_years)
        session.add(
            LabResult(
                order_id=lab_order.id,
                analyte_code=analyte.code,
                analyte_name=analyte.name,
                value=value,
                unit=analyte.unit,
                decimals=analyte.decimals,
                flag=flag,
                reference_low=reference.low,
                reference_high=reference.high,
                reference_text=reference.describe(analyte.decimals),
                note=analyte.note,
                recorded_at=resulted_at,
                recorded_by_user_id=nurse_user.id,
            )
        )


def _prescription(
    encounter: Encounter, medication: tuple[str, str, str, str, str], at: datetime, user: User
) -> Prescription:
    formulary = get_formulary()
    code, strength, form, dose, frequency = medication
    drug = formulary.drug(code)
    product = next(p for p in drug.products if (p.strength, p.form) == (strength, form))
    return Prescription(
        patient_id=encounter.patient_id,
        encounter_id=encounter.id,
        prescriber_user_id=user.id,
        drug_code=drug.code,
        drug_name=drug.name,
        formulary_version=formulary.version,
        strength=product.strength,
        form=product.form,
        route=product.route,
        dose=dose,
        frequency=frequency,
        start_on=local_date(at),
        issued_at=at,
        status=PrescriptionStatus.ACTIVE,
    )


def _diagnose(
    session: Session, encounter: Encounter, code: str, rank: DiagnosisRank, chronic: bool, at: datetime, user: User
) -> Diagnosis:
    icd = session.get(Icd10Code, code)
    assert icd is not None, code
    finished = encounter.status == EncounterStatus.FINISHED
    diagnosis = Diagnosis(
        patient_id=encounter.patient_id,
        encounter_id=encounter.id,
        code=code,
        description=icd.long_description,
        rank=rank,
        is_chronic=chronic,
        # Acute diagnoses resolve when their visit finishes, as in the application.
        clinical_status=ClinicalStatus.RESOLVED if finished and not chronic else ClinicalStatus.ACTIVE,
        resolved_on=at.date() if finished and not chronic else None,
        recorded_by_user_id=user.id,
        recorded_at=at,
    )
    session.add(diagnosis)
    return diagnosis


def _note(encounter: Encounter, author: User, sections: tuple[str, str, str, str], signed_at: datetime):
    subjective, objective, assessment, plan = sections
    return ClinicalNote(
        encounter_id=encounter.id,
        patient_id=encounter.patient_id,
        author_user_id=author.id,
        author_name=f"{author.first_name} {author.last_name}",
        kind=NoteKind.PROGRESS,
        status=NoteStatus.SIGNED,
        subjective=subjective,
        objective=objective,
        assessment=assessment,
        plan=plan,
        signed_at=signed_at,
    )


def _past_weekday(day: date, weeks: int) -> date:
    past = day - timedelta(weeks=weeks)
    while past.weekday() >= 5:
        past -= timedelta(days=1)
    return past


def _seed_history(
    session: Session,
    doctor: Practitioner,
    patients: dict[str, PatientProfile],
    today: date | None,
    doctor_user: User,
    nurse_user: User,
) -> int:
    anchor = patients["CS-DEMO-0001"]
    if session.scalar(select(Encounter.id).where(Encounter.patient_id == anchor.id)) is not None:
        return 0
    zone = get_settings().clinic_zone
    today = today or local_date(utc_now())
    for index, visit in enumerate(HISTORY):
        patient = patients[visit.mrn]
        start = datetime.combine(_past_weekday(today, visit.weeks_ago), time(14, 0), tzinfo=zone)
        start += timedelta(minutes=SLOT_MINUTES * (index % 4))
        appointment = Appointment(
            patient_id=patient.id,
            practitioner_id=doctor.id,
            start_at=start,
            end_at=start + timedelta(minutes=SLOT_MINUTES),
            status=AppointmentStatus.COMPLETED,
            source=AppointmentSource.RECEPTION,
            urgency=AppointmentUrgency.ROUTINE,
            reason=visit.complaint,
            checked_in_at=start - timedelta(minutes=10),
            consultation_started_at=start,
            completed_at=start + timedelta(minutes=20),
        )
        session.add(appointment)
        session.flush()
        encounter = Encounter(
            patient_id=patient.id,
            appointment_id=appointment.id,
            practitioner_id=doctor.id,
            status=EncounterStatus.FINISHED,
            started_at=start,
            finished_at=start + timedelta(minutes=20),
            chief_complaint=visit.complaint,
        )
        session.add(encounter)
        session.flush()
        session.add(
            _vitals(
                patient,
                visit.vitals,
                start - timedelta(minutes=5),
                appointment_id=appointment.id,
                encounter_id=encounter.id,
                recorded_by_user_id=nurse_user.id,
            )
        )
        for code, rank, chronic in visit.diagnoses:
            _diagnose(session, encounter, code, rank, chronic, start + timedelta(minutes=15), doctor_user)
        session.add(_note(encounter, doctor_user, visit.note, start + timedelta(minutes=18)))
        for medication in visit.medications:
            session.add(_prescription(encounter, medication, start + timedelta(minutes=17), doctor_user))
        for panel_code, values, reviewed in visit.labs:
            _order_labs(session, encounter, patient, panel_code, values, reviewed, start, doctor_user, nurse_user)
    formulary = get_formulary()
    for mrn, substance, reaction, severity in ALLERGIES:
        drug_code, drug_class = formulary.resolve_substance(substance)
        session.add(
            Allergy(
                patient_id=patients[mrn].id,
                substance=substance,
                category=AllergyCategory.MEDICATION,
                drug_code=drug_code,
                drug_class=drug_class,
                reaction=reaction,
                severity=severity,
                recorded_by_user_id=doctor_user.id,
            )
        )
        patients[mrn].allergies_reviewed_at = utc_now()
    for mrn in NO_KNOWN_ALLERGIES:
        patients[mrn].allergies_reviewed_at = utc_now()
    session.flush()
    return len(HISTORY)


def _seed_today(
    session: Session,
    doctor: Practitioner,
    patients: dict[str, PatientProfile],
    today: date | None,
    doctor_user: User,
    has_codes: bool,
) -> int:
    zone = get_settings().clinic_zone
    now = utc_now()
    today = today or local_date(now)
    if today.weekday() >= 5:
        return 0  # the clinic is closed at weekends
    day_start = datetime.combine(today, time(0, 0), tzinfo=zone)
    existing = session.scalar(
        select(Appointment.id).where(
            Appointment.practitioner_id == doctor.id,
            Appointment.start_at >= day_start,
            Appointment.start_at < day_start + timedelta(days=1),
        )
    )
    if existing is not None:
        return 0
    morning = datetime.combine(today, WEEKLY_BLOCKS[0][0], tzinfo=zone)
    created = 0
    for index, mrn, status, urgency, reason in TODAY:
        start = morning + timedelta(minutes=SLOT_MINUTES * index)
        arrived = start - timedelta(minutes=15)
        appointment = Appointment(
            patient_id=patients[mrn].id,
            practitioner_id=doctor.id,
            start_at=start,
            end_at=start + timedelta(minutes=SLOT_MINUTES),
            status=status,
            source=AppointmentSource.RECEPTION,
            urgency=urgency,
            reason=reason,
        )
        if status in (AppointmentStatus.CHECKED_IN, AppointmentStatus.IN_CONSULTATION, AppointmentStatus.COMPLETED):
            appointment.checked_in_at = min(arrived, now)
        if status in (AppointmentStatus.IN_CONSULTATION, AppointmentStatus.COMPLETED):
            appointment.consultation_started_at = min(start, now)
        if status == AppointmentStatus.COMPLETED:
            appointment.completed_at = min(start + timedelta(minutes=SLOT_MINUTES), now)
        session.add(appointment)
        session.flush()
        created += 1
        patient = patients[mrn]
        if mrn in TRIAGE_VITALS and appointment.checked_in_at is not None:
            session.add(_vitals(patient, TRIAGE_VITALS[mrn], appointment.checked_in_at, appointment_id=appointment.id))
        if appointment.consultation_started_at is None:
            continue
        finished = status == AppointmentStatus.COMPLETED
        encounter = Encounter(
            patient_id=patient.id,
            appointment_id=appointment.id,
            practitioner_id=doctor.id,
            status=EncounterStatus.FINISHED if finished else EncounterStatus.IN_PROGRESS,
            started_at=appointment.consultation_started_at,
            finished_at=appointment.completed_at,
            chief_complaint=reason,
        )
        session.add(encounter)
        session.flush()
        for vitals in session.scalars(select(VitalSigns).where(VitalSigns.appointment_id == appointment.id)):
            vitals.encounter_id = encounter.id
        if finished and has_codes and appointment.completed_at is not None:
            _diagnose(session, encounter, "I10", DiagnosisRank.PRIMARY, True, appointment.completed_at, doctor_user)
            note = (
                "Home readings now around 135/85 on amlodipine. No side effects.",
                "BP 138/86. Ankles: no oedema.",
                "Hypertension, improving on treatment.",
                "Continue amlodipine 5 mg. Recheck in 3 months.",
            )
            session.add(_note(encounter, doctor_user, note, appointment.completed_at))
    return created


def main() -> None:
    with SessionLocal() as session:
        try:
            counts = seed(session)
            session.commit()
        except Exception:
            session.rollback()
            raise
    print("Demo clinic: " + ", ".join(f"{name}={count}" for name, count in counts.items()))


if __name__ == "__main__":
    main()
