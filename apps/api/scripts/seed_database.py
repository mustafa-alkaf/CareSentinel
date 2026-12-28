"""Seed required system roles without creating user accounts."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models.identity import Role

# Must match the realm roles in infra/keycloak/caresentinel-realm.json and app.core.security.Role.
SYSTEM_ROLES = {
    "patient": "Person receiving care and using self-service features.",
    "doctor": "Licensed physician who conducts consultations and approves clinical documentation.",
    "nurse": "Nurse who records vitals and supports consultations.",
    "receptionist": "Front-desk staff who register patients and manage appointments.",
    "clinic_admin": "Administrator of clinic operations, staff and platform governance.",
    "public_health_analyst": "Analyst with access to de-identified population health data only.",
}


@dataclass
class SeedSummary:
    created: int = 0
    skipped: int = 0
    updated: int = 0


def seed_roles(session: Session) -> SeedSummary:
    """Create or reconcile system roles in the supplied transaction."""
    summary = SeedSummary()
    existing = {role.name: role for role in session.scalars(select(Role)).all()}
    for name, description in SYSTEM_ROLES.items():
        role = existing.get(name)
        if role is None:
            session.add(Role(name=name, description=description, is_system=True))
            summary.created += 1
        elif role.description != description or not role.is_system:
            role.description = description
            role.is_system = True
            summary.updated += 1
        else:
            summary.skipped += 1
    session.flush()
    return summary


def main() -> None:
    with SessionLocal() as session:
        try:
            summary = seed_roles(session)
            session.commit()
        except Exception:
            session.rollback()
            raise
    print(f"Roles: created={summary.created} updated={summary.updated} skipped={summary.skipped}")


if __name__ == "__main__":
    main()
