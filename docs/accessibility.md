# Accessibility

A clinic platform is used by people who are tired, in pain, in a hurry, or not looking at the
screen at all. This page records what was audited, what it found, what was fixed and what is
honestly still missing.

## What is checked, and how

`apps/web/tests/e2e/accessibility.spec.ts` runs [axe-core](https://github.com/dequelabs/axe-core)
against **seventeen screens** in a real browser, against the real API, each signed in as the role
that is meant to use it — a screen rendered behind an access-denied card is not the screen. It
checks the WCAG 2.0 and 2.1 A and AA rule sets. Three further tests check what axe cannot:

- the keyboard alone reaches the content, the navigation and the sign-out;
- **every** tab stop on a screen shows a visible focus indicator, not only the first;
- every screen announces itself with exactly one first-level heading.

It runs in CI beside the other browser tests, so a regression fails a pull request.

### What this does not prove

Automated testing finds the violations a machine can find: a missing name, a contrast ratio, a
broken landmark, a table whose headers are not headers. It cannot tell whether a screen makes
sense to somebody who cannot see it. Published estimates put automated coverage at roughly
a third of WCAG failures, and that is the right way to read a clean run here: a floor, not a
ceiling. The E5 usability study is where the rest should be found, and it has not been run.

No audit has been done with an actual screen reader, and nobody who uses one has tried the
product. That is the largest gap on this page.

## What the audit found

The first run failed on every screen. Ten distinct rules, in descending order of how many
people they affect:

| Rule | Where | What was wrong |
|---|---|---|
| `html-has-lang`, `document-title` | every screen | `index.html` was a two-line fragment: no `<html>`, no language, no `<head>`, no title. A screen reader announced nothing for the document and read English in whatever voice it defaulted to. |
| `color-contrast` | every screen | **Every status colour in the PrimeReact theme** fails AA for small text: white on the primary teal is 2.49:1, white on the info blue 2.77:1, warning message text 2.76:1, where 4.5:1 is required. |
| `select-name` (critical) | the filters | The hidden native `<select>` a dropdown renders for form submission carries no label. |
| `aria-command-name` | the filters | The dropdown's chevron is announced as a second, nameless control beside the combobox. |
| `aria-required-children` (critical), `listitem`, `aria-input-field-name` | the symptom checker | The chips field is rendered as a listbox of options containing a text input, which is invalid three ways at once. |
| `scrollable-region-focusable` | tables | A table's scroll container can be panned with a mouse and not reached with a keyboard. |
| `nested-interactive` | the surveillance chart | The chart was `role="img"` with focusable columns inside it. Children of `role="img"` are presentational, so those columns were invalid markup a screen reader may never reach. |

Two things were also found by the tests that are not axe rules: several screens render a
loading, error or empty state with **no first-level heading at all**, so the screen does not say
what it is; and `/clinic/results` is the doctor's worklist, not the nurse's, which is why writing
the audit needed the real roles.

## What was done

**The document now exists.** `index.html` declares the language, a character set, a viewport and
a title, and says the product is a research preview and not a medical device. Because this is a
single-page application, the title is then replaced per screen (`src/app/title.ts`), and a polite
live region announces the screen's name on navigation — changing the view without changing the
document is what makes an application fast and what makes it silent. Most names come from the
navigation, so the tab and the sidebar cannot disagree, and a patient's name is never put in the
tab: a detail screen is called "Patient record", not the patient.

**The theme's colours are replaced as it loads** (`theme-contrast.ts`). An override stylesheet
cannot do this honestly: the theme compiles its palette to 87 literal occurrences of the primary
colour alone, across backgrounds, borders, text, fills and strokes, so an override layer would be
a guess about which components happen to be on screen. Each replacement steps one stop darker on
the same ramp, so the design is recognisably itself:

| | Theme | Replacement | Contrast |
|---|---|---|---|
| Primary | `#14b8a6` | `#0f766e` | 2.49 → 5.47 |
| Info | `#0ea5e9` | `#0369a1` | 2.77 → 5.93 |
| Success | `#22c55e` | `#15803d` | 2.28 → 5.02 |
| Warning | `#f97316` | `#b45309` | 2.80 → 5.02 |
| Danger | `#ef4444` | `#b91c1c` | 3.76 → 6.47 |
| Message text (info / success / warn / error) | `#3b82f6` / `#1ea97c` / `#cc8925` / `#ff5757` | `#1d4ed8` / `#047857` / `#8a5a00` / `#b91c1c` | 2.76–3.22 → 5.09–5.88 |

Every one of these is used by the theme as text or as a solid background behind white text, and
never as a pale background behind dark text, so darkening improves every pair it touches and
worsens none. `tests/accessibility.test.ts` asserts that each colour replaced really was a
failure and each replacement really passes — and checks the ratio calculation itself against
black on white, which is exactly 21:1.

Three of this application's own colours were also wrong. A muted table row was dimmed with
`opacity: 0.6`, which dims the text along with the row and took it to 2.5:1; a cancelled
appointment is said in words anyway, so the row is now a colour rather than a veil. The active
navigation link was 4.15:1 — the one link that says where the user is. PrimeReact's secondary
text was 4.49:1 on this application's background, a failure by one hundredth.

**The library's markup is corrected in one place** (`src/app/primereact-accessibility.ts`),
through PrimeReact's passthrough API rather than at each of twenty-odd call sites, where the next
new one would be missed. Each entry records what the audit found and why the fix is the fix. Two
are worth reading as decisions rather than repairs:

- The hidden `<select>` is taken out of the layout, not merely marked `aria-hidden` — a hidden
  element must not contain anything focusable, and a `<select>` always is, so hiding it alone
  trades one violation for another. That it could be removed at all depends on nothing here
  submitting a native form.
- The chips field gives up its role rather than changing it. `role="list"` fails for the same
  reason `listbox` does: the text input is a child of that element, and a list may only hold list
  items, so the input is invalid inside it however the `<li>` around it is labelled. Moving the
  input out would mean reimplementing the component. The cost is that the number of entries is no
  longer announced as "list, 3 items"; the gain is markup that is valid and therefore read the
  same way by every screen reader rather than repaired differently by each.

**The surveillance chart is a group, not an image.** Each column can be focused for its own
value, which is incompatible with `role="img"`. A labelled group is announced on entry the same
way and what it contains stays navigable. The withheld-count hatching and the alarm markers were
already labelled in text rather than only drawn, and every number is still in a table below the
chart (see [surveillance.md](surveillance.md)).

**The skip link draws a real outline.** The application replaces the browser's focus ring with a
box shadow, which an element positioned off-screen until focus has no room to show — so the first
thing a keyboard user reaches was the one thing with no visible focus. The test now walks twelve
tab stops rather than one, because anything that sets `box-shadow` for its own purposes loses the
replacement without losing the removal.

## What is still missing

- **Nobody who uses a screen reader has tried it.** Listed first because it matters most.
- **A screen in its loading or error state still has no heading** on several pages. The audit
  catches only the states it happens to see. The invariant worth having — a screen always says
  what it is, in every state — needs the heading to come from the shell rather than from each
  page, which is a refactor of fifteen files and has not been done.
- **Dark mode does not exist.** The application is light only, so there is one theme to audit and
  no second set of contrast ratios. A forced-colors and print fallback exists for the chart alone.
- **No reduced-motion handling.** PrimeReact's ripple is on; nothing honours
  `prefers-reduced-motion`.
- **Zoom and reflow (WCAG 1.4.10) are untested.** Nothing has been checked at 400% or at a
  320px viewport.
- **The WebSocket-driven queue board updates without announcing it.** A row appearing in a live
  table is silent for a screen-reader user.
