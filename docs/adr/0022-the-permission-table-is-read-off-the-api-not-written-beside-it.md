# ADR 0022: The permission table is read off the API, not written beside it

**Status:** Accepted

## Context

Authorization here is declared route by route: a guard on the router, a guard on the route,
or a decision inside the handler where the rule depends on the row — a patient reading their
own record, a doctor needing a care relationship (ADR 0008). That is the right shape for the
rules, and it has one bad property: **a route with no guard looks exactly like a route whose
test nobody has written yet.** Both are silent. Ninety-three routes in, no reviewer can hold
the set in their head, and the usual answer — a table of endpoints and roles kept in the
documentation — is worse than no table, because a stale one is read as a statement about what
is protected.

The feature tests check that the right caller is let through. Nothing checked the complement:
that nobody else is. No test could, route by route, because the thing to be tested is a
property of the set — and the set changes every time somebody adds an endpoint.

## Decision

**The application is the permission table.** `app/api/surface.py` walks the route tree and
reads each route's guards back out of its dependency graph: whether reaching the handler
requires a validated token, and which roles the guards name. `require_roles` records its roles
on the dependency it returns so they can be read rather than re-declared.

Three things follow from that inventory, and they are the point of it:

1. **Every open route is written down, with a reason.** `ANONYMOUS_BY_DESIGN` maps each
   route that answers a caller who sent no token to a sentence saying why it may. A test
   asserts the set matches the application exactly. A route added without a guard appears as
   open, is not in the list, and fails the build: the only ways out are to guard it or to
   argue in writing that it needs none.
2. **The authorization matrix is tested by sending requests.** For every guarded route and
   every role its guard does not name, a real request must come back 403. This works because
   permission is decided before the body is read or the row is looked up — which is also what
   keeps a refused caller from learning whether the row exists.
3. **`docs/api-surface.md` is generated** by `make api-surface`, and CI fails if the
   committed copy is stale.

## What it found

The test written to check that nothing is open found that four routes admitted a caller whose
token carried **no role at all** — the clinic's departments, its practitioners, the symptom
vocabulary and the assistant's state. Each had been guarded with "must be signed in", which had
been taken to mean "must be somebody". Keycloak will issue a valid token to an account that
exists and has not been given a role yet: a staff member half set up, a registration that
stopped partway. `require_any_role` now says the intended thing — any caller the clinic has
given a part to play — and `/appointments/mine` asks for the patient role, since only a patient
has appointments of their own.

One route still answers a role-less caller, and is declared as doing so: `GET /me`. It answers
"who am I, and what may I do?", whose honest answer for such an account is "nothing". Refusing
it would leave that caller with an error and no way to find out what is wrong, and it returns
only the claims already in the caller's own token.

## Consequences

- A new route cannot be added silently. That is the whole benefit, and it is also the cost:
  anyone adding a genuinely public endpoint has to write a sentence about it.
- The inventory sees dependencies, not handler bodies. A route that admits any signed-in
  caller and then decides for itself is reported as "any signed-in user" with no roles, which
  is honest about the guard and says nothing about the rule inside. The tests beside each
  feature remain the only check on those rules; this is a statement about the door, not the
  room.
- It depends on FastAPI's internals — the route tree and the dependency graph — which are not
  a stable interface. Two tests therefore check the inventory itself against applications
  whose answer is known, including one with a router included inside another router, because
  a blind inventory would make every test above it pass.
- `require_roles` now carries an attribute for the benefit of a reader rather than the
  request. That is a small impurity, and the alternative — a second place listing each route's
  roles — is the thing this ADR exists to avoid.
