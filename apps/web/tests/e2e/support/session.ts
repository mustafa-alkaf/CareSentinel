import { createSign } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import type { Page } from '@playwright/test';

/** Must match the API's OIDC_ISSUER in the e2e environment (see the CI workflow and README). */
export const E2E_ISSUER =
  process.env.E2E_OIDC_ISSUER ?? 'http://e2e.caresentinel.invalid/realms/caresentinel';
const AUTHORITY = process.env.VITE_OIDC_AUTHORITY ?? 'http://localhost:8080/realms/caresentinel';
const CLIENT_ID = process.env.VITE_OIDC_CLIENT_ID ?? 'caresentinel-web';
const AUTH_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', '.auth');

export type DemoUser = {
  username: string;
  name: string;
  roles: string[];
};

export const USERS = {
  patient: { username: 'patient.demo', name: 'Aisha Rahman', roles: ['patient'] },
  doctor: { username: 'doctor.demo', name: 'Daniel Okafor', roles: ['doctor'] },
  // A demo practitioner with no appointments with the demo patients (no Keycloak login needed here).
  otherDoctor: { username: 'grace.lee', name: 'Grace Lee', roles: ['doctor'] },
  nurse: { username: 'nurse.demo', name: 'Priya Nair', roles: ['nurse'] },
  reception: { username: 'reception.demo', name: 'Lucas Silva', roles: ['receptionist'] },
  admin: { username: 'admin.demo', name: 'Mei Chen', roles: ['clinic_admin'] },
  analyst: { username: 'analyst.demo', name: 'Noor Haddad', roles: ['public_health_analyst'] },
} satisfies Record<string, DemoUser>;

const base64url = (value: string | Buffer) => Buffer.from(value).toString('base64url');

export function signToken(
  user: DemoUser,
  lifetimeSeconds = 3600,
): { token: string; expiresAt: number } {
  const now = Math.floor(Date.now() / 1000);
  const [given, family] = user.name.split(' ');
  const claims = {
    iss: E2E_ISSUER,
    aud: 'caresentinel-api',
    sub: `e2e-${user.username}`,
    iat: now,
    exp: now + lifetimeSeconds,
    preferred_username: user.username,
    name: user.name,
    given_name: given,
    family_name: family,
    email: `${user.username}@caresentinel.local`,
    email_verified: true,
    realm_access: { roles: user.roles },
  };
  const header = { alg: 'RS256', typ: 'JWT', kid: readFileSync(join(AUTH_DIR, 'kid.txt'), 'utf8') };
  const unsigned = `${base64url(JSON.stringify(header))}.${base64url(JSON.stringify(claims))}`;
  const signature = createSign('RSA-SHA256')
    .update(unsigned)
    .sign(readFileSync(join(AUTH_DIR, 'private.pem')));
  return { token: `${unsigned}.${base64url(signature)}`, expiresAt: claims.exp };
}

/** Start the page signed in as `user`, exactly as if the OIDC login had just completed. */
export async function signInAs(page: Page, user: DemoUser): Promise<void> {
  const { token, expiresAt } = signToken(user);
  const stored = {
    access_token: token,
    token_type: 'Bearer',
    scope: 'openid profile email',
    expires_at: expiresAt,
    profile: {
      sub: `e2e-${user.username}`,
      name: user.name,
      preferred_username: user.username,
      email: `${user.username}@caresentinel.local`,
      realm_access: { roles: user.roles },
    },
  };
  await page.addInitScript(([key, value]) => window.sessionStorage.setItem(key, value), [
    `oidc.user:${AUTHORITY}:${CLIENT_ID}`,
    JSON.stringify(stored),
  ] as const);
}
