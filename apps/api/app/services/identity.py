"""Just-in-time provisioning of local user records from validated tokens.

Keycloak is the source of truth for identity, credentials and roles. On a user's
first authenticated request a local ``users`` row is created, so clinical records,
audit events and consents can reference a stable internal user id. Roles are
re-synchronized whenever the token's roles change.
"""

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import Principal
from app.models.identity import Role, User, UserRole
from app.services.directory import link_practitioner_by_verified_email
from app.services.patients import link_patient_by_verified_email


def _role_ids(db: Session, names: frozenset[str]) -> set:
    if not names:
        return set()
    existing = {role.name: role for role in db.scalars(select(Role).where(Role.name.in_(names))).all()}
    for name in names - existing.keys():
        # Roles are normally seeded; creating a missing one keeps login working on a fresh database.
        role = Role(name=name, description=None, is_system=True)
        db.add(role)
        existing[name] = role
    db.flush()
    return {role.id for role in existing.values()}


def sync_user(db: Session, principal: Principal) -> User:
    """Create or update the local user for ``principal`` and commit only if something changed."""
    user = db.scalar(select(User).where(User.external_subject == principal.subject))
    changed = False
    if user is None:
        user = User(
            external_subject=principal.subject,
            email=principal.email,
            first_name=principal.given_name or "",
            last_name=principal.family_name or "",
            is_active=True,
            is_verified=True,
        )
        db.add(user)
        try:
            db.flush()
        except IntegrityError:
            # Another request provisioned the same user concurrently.
            db.rollback()
            existing = db.scalar(select(User).where(User.external_subject == principal.subject))
            if existing is None:
                raise
            user = existing
        else:
            changed = True
    else:
        for attribute, value in (
            ("email", principal.email),
            ("first_name", principal.given_name or ""),
            ("last_name", principal.family_name or ""),
        ):
            if getattr(user, attribute) != value:
                setattr(user, attribute, value)
                changed = True

    wanted = _role_ids(db, principal.roles)
    current = set(db.scalars(select(UserRole.role_id).where(UserRole.user_id == user.id)).all())
    if wanted != current:
        if current - wanted:
            db.execute(delete(UserRole).where(UserRole.user_id == user.id, UserRole.role_id.in_(current - wanted)))
        for role_id in wanted - current:
            db.add(UserRole(user_id=user.id, role_id=role_id))
        changed = True

    if link_practitioner_by_verified_email(db, user, principal):
        changed = True
    if link_patient_by_verified_email(db, user, principal):
        changed = True

    if changed:
        db.commit()
    return user
