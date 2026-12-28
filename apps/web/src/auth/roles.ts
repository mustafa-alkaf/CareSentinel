/** Realm roles. Must match infra/keycloak/caresentinel-realm.json and the API's Role enum. */
export const ROLES = [
  'patient',
  'doctor',
  'nurse',
  'receptionist',
  'clinic_admin',
  'public_health_analyst',
] as const;

export type Role = (typeof ROLES)[number];

export const ROLE_LABELS: Record<Role, string> = {
  patient: 'Patient',
  doctor: 'Doctor',
  nurse: 'Nurse',
  receptionist: 'Receptionist',
  clinic_admin: 'Clinic admin',
  public_health_analyst: 'Public health analyst',
};

const isRole = (value: unknown): value is Role =>
  typeof value === 'string' && (ROLES as readonly string[]).includes(value);

/** Read platform roles from token claims, ignoring Keycloak's built-in roles. */
export function rolesFromClaims(claims: unknown): Role[] {
  if (!claims || typeof claims !== 'object') return [];
  const realmAccess = (claims as { realm_access?: { roles?: unknown } }).realm_access;
  const roles = Array.isArray(realmAccess?.roles) ? realmAccess.roles : [];
  return roles.filter(isRole);
}

/** True when no roles are required, or the user holds at least one of them. */
export function hasAnyRole(userRoles: readonly Role[], required?: readonly Role[]): boolean {
  return !required || required.length === 0 || required.some((role) => userRoles.includes(role));
}
