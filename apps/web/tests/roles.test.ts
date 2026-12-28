import { describe, expect, it } from 'vitest';
import { hasAnyRole, rolesFromClaims } from '../src/auth/roles';
import { visibleNavigation } from '../src/app/navigation';

describe('rolesFromClaims', () => {
  it('keeps platform roles and drops Keycloak built-ins', () => {
    const claims = { realm_access: { roles: ['doctor', 'offline_access', 'uma_authorization'] } };
    expect(rolesFromClaims(claims)).toEqual(['doctor']);
  });

  it('handles missing or malformed claims', () => {
    expect(rolesFromClaims(undefined)).toEqual([]);
    expect(rolesFromClaims({ realm_access: { roles: 'doctor' } })).toEqual([]);
  });
});

describe('hasAnyRole', () => {
  it('allows when nothing is required', () => {
    expect(hasAnyRole([], undefined)).toBe(true);
  });

  it('requires at least one matching role', () => {
    expect(hasAnyRole(['nurse'], ['doctor', 'nurse'])).toBe(true);
    expect(hasAnyRole(['patient'], ['clinic_admin'])).toBe(false);
  });
});

describe('visibleNavigation', () => {
  const paths = (isAuthenticated: boolean, roles: Parameters<typeof visibleNavigation>[1]) =>
    visibleNavigation(isAuthenticated, roles).flatMap((s) => s.items.map((i) => i.path));

  it('shows anonymous visitors only public pages', () => {
    const visible = paths(false, []);
    expect(visible).toContain('/symptom-assessment');
    expect(visible).not.toContain('/account');
    expect(visible).not.toContain('/admin/audit-log');
  });

  it('shows the audit log only to clinic admins', () => {
    expect(paths(true, ['doctor'])).not.toContain('/admin/audit-log');
    expect(paths(true, ['clinic_admin'])).toContain('/admin/audit-log');
    expect(paths(true, ['doctor'])).toContain('/account');
  });
});
