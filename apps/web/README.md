# CareSentinel web app

React 19, TypeScript, Vite, PrimeReact, TanStack Query, React Hook Form + Zod, and `oidc-client-ts` for sign-in.

```bash
cp .env.example .env
npm ci
npm run dev        # http://127.0.0.1:5173 (API on :8000 and Keycloak on :8080 must be running)
```

## Structure

```text
src/app/          App root, router, navigation (with role rules), query client
src/auth/         OIDC config, session hook, RequireAuth guard, roles, sign-in callback
src/features/     Feature folders: clinic (patients, booking, queue, my care), record
                  (the clinical record and the visit workspace), assistant (the AI
                  interview, triage decision and grounding components), assessments,
                  account, admin (audit log), roadmap
src/pages/        Dashboard, catalogue and status pages
src/services/     API client (attaches the access token) and query functions
```

Navigation and route guards only hide what a user cannot use; the API enforces every permission.

## Checks

```bash
npm run format:check && npm run lint && npm run typecheck
npm test           # Vitest unit tests
npm run test:e2e   # Playwright; easiest via `make e2e` from the repository root
npm run build
```

PrimeReact is the only component library. Shared colours, spacing and focus styles live in `src/styles/app.css`.
