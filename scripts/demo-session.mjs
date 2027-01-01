// Writes apps/web/public/demo.html: a local, development-only way into the running app.
//
// A real sign-in goes through Keycloak, which needs Docker. This mints an access token for each
// demo role with the same throwaway key the browser tests use (apps/web/tests/e2e/.auth), and
// writes a page that puts one in session storage exactly where the OIDC library would have left
// it. The app then behaves as if the login had just completed, because as far as it can tell it
// has: the token is a real RS256 token and the API really validates it against the same key.
//
// The claims below are the twin of apps/web/tests/e2e/support/session.ts, which is the authority
// for the test path. Change the roles or usernames in one and change them in the other.
//
// The generated page and the keys behind it are git-ignored. They are worthless anywhere else:
// the key is regenerated on demand and no deployment trusts it.
import { createSign } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const AUTH_DIR = join(HERE, '..', 'apps', 'web', 'tests', 'e2e', '.auth');
const PUBLIC_DIR = join(HERE, '..', 'apps', 'web', 'public');

const ISSUER = process.env.DEMO_OIDC_ISSUER ?? 'http://e2e.caresentinel.invalid/realms/caresentinel';
const AUTHORITY = process.env.VITE_OIDC_AUTHORITY ?? 'http://localhost:8080/realms/caresentinel';
const CLIENT_ID = process.env.VITE_OIDC_CLIENT_ID ?? 'caresentinel-web';
const LIFETIME_SECONDS = Number(process.env.DEMO_TOKEN_SECONDS ?? 12 * 3600);

/** The seeded demo staff and patient, with what each is there to show. */
const USERS = [
  {
    username: 'reception.demo',
    name: 'Lucas Silva',
    roles: ['receptionist'],
    shows: 'Register and search patients, book appointments, run the waiting room.',
    start: '/clinic/queue',
  },
  {
    username: 'nurse.demo',
    name: 'Priya Nair',
    roles: ['nurse'],
    shows: 'Triage the queue, record vitals and NEWS2, start a visit.',
    start: '/clinic/queue',
  },
  {
    username: 'doctor.demo',
    name: 'Daniel Okafor',
    roles: ['doctor'],
    shows: 'The clinical record, prescribing with safety checks, labs, and the AI assistant.',
    start: '/clinic/queue',
  },
  {
    username: 'patient.demo',
    name: 'Aisha Rahman',
    roles: ['patient'],
    shows: 'A patient reading their own record, booking, and the symptom interview.',
    start: '/my/health',
  },
  {
    username: 'analyst.demo',
    name: 'Noor Haddad',
    roles: ['public_health_analyst'],
    shows: 'Syndromic surveillance: the series, the withheld counts, the alarms, the forecast.',
    start: '/surveillance',
  },
  {
    username: 'admin.demo',
    name: 'Mei Chen',
    roles: ['clinic_admin'],
    shows: 'Departments, schedules, the audit trail and who read what.',
    start: '/admin/audit-log',
  },
];

function signToken(user) {
  const now = Math.floor(Date.now() / 1000);
  const [given, family] = user.name.split(' ');
  const claims = {
    iss: ISSUER,
    aud: 'caresentinel-api',
    sub: `demo-${user.username}`,
    iat: now,
    exp: now + LIFETIME_SECONDS,
    preferred_username: user.username,
    name: user.name,
    given_name: given,
    family_name: family,
    email: `${user.username}@caresentinel.local`,
    email_verified: true,
    realm_access: { roles: user.roles },
  };
  const header = { alg: 'RS256', typ: 'JWT', kid: readFileSync(join(AUTH_DIR, 'kid.txt'), 'utf8') };
  const encode = (value) => Buffer.from(value).toString('base64url');
  const unsigned = `${encode(JSON.stringify(header))}.${encode(JSON.stringify(claims))}`;
  const signature = createSign('RSA-SHA256')
    .update(unsigned)
    .sign(readFileSync(join(AUTH_DIR, 'private.pem')));
  return {
    access_token: `${unsigned}.${encode(signature)}`,
    token_type: 'Bearer',
    scope: 'openid profile email',
    expires_at: claims.exp,
    profile: {
      sub: claims.sub,
      name: user.name,
      preferred_username: user.username,
      email: claims.email,
      realm_access: { roles: user.roles },
    },
  };
}

if (!existsSync(join(AUTH_DIR, 'private.pem'))) {
  console.error(`No signing key in ${AUTH_DIR}. Run scripts/run-demo.sh, which makes one.`);
  process.exit(1);
}

const sessions = USERS.map((user) => ({ ...user, session: signToken(user) }));
const expires = new Date(sessions[0].session.expires_at * 1000).toLocaleString();

const cards = sessions
  .map(
    (user) => `      <li>
        <button type="button" data-user="${user.username}" data-start="${user.start}">
          <strong>${user.name}</strong>
          <span class="role">${user.roles.join(', ').replace(/_/g, ' ')}</span>
          <span class="shows">${user.shows}</span>
        </button>
      </li>`,
  )
  .join('\n');

const page = `<!DOCTYPE html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <meta name="robots" content="noindex, nofollow" />
    <title>CareSentinel · choose a demo role</title>
    <style>
      :root { color-scheme: light; }
      body { margin: 0; padding: 2.5rem 1.5rem; font-family: system-ui, -apple-system, 'Segoe UI', sans-serif;
             color: #1f2933; background: #f4f7f8; }
      main { max-width: 52rem; margin: 0 auto; }
      h1 { margin: 0 0 0.25rem; font-size: 1.6rem; }
      p { line-height: 1.5; }
      .note { background: #fff8e6; border-left: 4px solid #8a5a00; padding: 0.75rem 1rem; border-radius: 4px; }
      ul { list-style: none; padding: 0; display: grid; gap: 0.75rem; grid-template-columns: repeat(auto-fit, minmax(16rem, 1fr)); }
      button { width: 100%; height: 100%; text-align: left; display: grid; gap: 0.3rem; cursor: pointer;
               background: #fff; border: 1px solid #cbd5dc; border-radius: 8px; padding: 1rem; font: inherit; }
      button:hover { border-color: #046670; }
      button:focus-visible { outline: 3px solid #046670; outline-offset: 2px; }
      strong { font-size: 1.05rem; }
      .role { color: #046670; font-weight: 600; font-size: 0.85rem; text-transform: capitalize; }
      .shows { color: #566a70; font-size: 0.9rem; line-height: 1.4; }
      footer { margin-top: 2rem; color: #566a70; font-size: 0.85rem; }
      code { background: #e8edee; padding: 0.1rem 0.3rem; border-radius: 3px; }
    </style>
  </head>
  <body>
    <main>
      <h1>CareSentinel</h1>
      <p>Pick somebody to be. The app opens signed in as them.</p>
      <p class="note">
        <strong>Development only.</strong> These sessions are signed with a throwaway key generated on
        this machine, for a clinic of invented people. No real patient data is involved, and nothing
        outside this laptop trusts the key.
      </p>
      <ul>
${cards}
      </ul>
      <footer>
        <p>Sessions expire ${expires}. Re-run <code>./scripts/run-demo.sh</code> for new ones.</p>
        <p>Signing out returns you to Keycloak, which is not running here — come back to
        <code>/demo.html</code> to change role instead.</p>
      </footer>
    </main>
    <script>
      const SESSIONS = ${JSON.stringify(Object.fromEntries(sessions.map((u) => [u.username, u.session])))};
      const KEY = ${JSON.stringify(`oidc.user:${AUTHORITY}:${CLIENT_ID}`)};
      for (const button of document.querySelectorAll('button[data-user]')) {
        button.addEventListener('click', () => {
          window.sessionStorage.setItem(KEY, JSON.stringify(SESSIONS[button.dataset.user]));
          window.location.href = button.dataset.start;
        });
      }
    </script>
  </body>
</html>
`;

mkdirSync(PUBLIC_DIR, { recursive: true });
writeFileSync(join(PUBLIC_DIR, 'demo.html'), page);
console.log(`Demo sign-in page written to ${join(PUBLIC_DIR, 'demo.html')} (valid until ${expires})`);
