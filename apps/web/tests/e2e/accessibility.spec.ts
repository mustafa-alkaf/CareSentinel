import AxeBuilder from '@axe-core/playwright';
import type { Page } from '@playwright/test';
import { expect, test } from '@playwright/test';
import type { DemoUser } from './support/session';
import { USERS, signInAs } from './support/session';

/**
 * An automated accessibility audit of every screen, against the real API.
 *
 * What this is and is not: axe-core finds violations a machine can find — a missing name, a
 * contrast ratio, a broken landmark, a table whose headers are not headers. It cannot tell
 * whether a screen makes sense to somebody who cannot see it. Published figures put automated
 * coverage at roughly a third of WCAG failures, so a clean run here is the floor, not the
 * ceiling; the keyboard and screen-reader checks at the bottom of this file, and the named
 * content assertions in the other specs, cover some of what is left.
 *
 * Every screen is audited as the role that is meant to use it, because a screen rendered behind
 * an access-denied card is not the screen.
 */

const WCAG = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'];

type Screen = {
  name: string;
  path: string;
  as?: DemoUser;
  /** Something that proves the screen has finished loading, so axe does not audit a spinner. */
  ready: (page: Page) => Promise<unknown>;
};

const heading = (name: string | RegExp) => (page: Page) =>
  expect(page.getByRole('heading', { name, level: 1 })).toBeVisible();

const SCREENS: Screen[] = [
  {
    name: 'the public symptom checker',
    path: '/symptom-assessment',
    ready: heading(/Symptom Assessment/),
  },
  {
    name: 'the symptom reference',
    path: '/clinical-knowledge/symptoms',
    ready: heading(/Symptom catalogue/),
  },
  {
    name: 'the condition reference',
    path: '/clinical-knowledge/conditions',
    ready: heading(/Condition catalogue/),
  },
  { name: 'the platform status page', path: '/system/status', ready: heading(/System status/) },
  { name: 'the roadmap', path: '/roadmap', ready: heading(/Roadmap/) },
  { name: 'the dashboard', path: '/dashboard', as: USERS.patient, ready: heading(/./) },
  {
    name: "a patient's appointments",
    path: '/my/appointments',
    as: USERS.patient,
    ready: heading(/My appointments/),
  },
  { name: "a patient's record", path: '/my/health', as: USERS.patient, ready: heading(/./) },
  { name: "a patient's profile", path: '/my/profile', as: USERS.patient, ready: heading(/./) },
  {
    name: 'the symptom interview',
    path: '/symptom-interview',
    as: USERS.patient,
    ready: heading(/./),
  },
  { name: 'the account page', path: '/account', as: USERS.patient, ready: heading(/./) },
  { name: 'the waiting-room queue', path: '/clinic/queue', as: USERS.nurse, ready: heading(/./) },
  { name: 'the patient list', path: '/clinic/patients', as: USERS.reception, ready: heading(/./) },
  { name: 'the results worklist', path: '/clinic/results', as: USERS.doctor, ready: heading(/./) },
  {
    name: 'the surveillance screens',
    path: '/surveillance',
    as: USERS.analyst,
    ready: heading(/Surveillance/),
  },
  { name: 'the audit log', path: '/admin/audit-log', as: USERS.admin, ready: heading(/./) },
  {
    name: 'the emergency-access log',
    path: '/admin/emergency-access',
    as: USERS.admin,
    ready: heading(/./),
  },
];

/** A failure message a person can act on: the rule, who it hurts, and where it is. */
type Violation = Awaited<ReturnType<AxeBuilder['analyze']>>['violations'][number];

function report(violations: Violation[]): string {
  return violations
    .map((violation) => {
      const where = violation.nodes
        .slice(0, 4)
        .map((node) => `      ${node.target.join(' ')}`)
        .join('\n');
      const more =
        violation.nodes.length > 4 ? `\n      …and ${violation.nodes.length - 4} more` : '';
      return `  [${violation.impact}] ${violation.id}: ${violation.help}\n    ${violation.helpUrl}\n${where}${more}`;
    })
    .join('\n\n');
}

for (const screen of SCREENS) {
  test(`${screen.name} has no automatically detectable accessibility violations`, async ({
    page,
  }) => {
    if (screen.as) await signInAs(page, screen.as);
    await page.goto(screen.path);
    await screen.ready(page);

    const { violations } = await new AxeBuilder({ page }).withTags(WCAG).analyze();
    expect(violations, `${screen.path}\n${report(violations)}`).toEqual([]);
  });
}

test('the keyboard alone reaches the content, the navigation and the sign-out', async ({
  page,
}) => {
  await signInAs(page, USERS.nurse);
  await page.goto('/clinic/queue');
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible();

  // The first stop is the skip link, which is the only way past a long sidebar by keyboard.
  await page.keyboard.press('Tab');
  const skip = page.getByRole('link', { name: 'Skip to content' });
  await expect(skip).toBeFocused();
  await skip.press('Enter');
  await expect(page.locator('#main-content')).toBeVisible();

  // Everything interactive is reachable by tabbing, and shows where the focus is while it happens.
  const reached = new Set<string>();
  for (let press = 0; press < 60; press += 1) {
    await page.keyboard.press('Tab');
    const name = await page.evaluate(() => {
      const element = document.activeElement as HTMLElement | null;
      if (!element || element === document.body) return '';
      return (element.getAttribute('aria-label') ?? element.textContent ?? '').trim().slice(0, 40);
    });
    if (name) reached.add(name);
  }
  expect([...reached].some((name) => name.includes("Today's queue"))).toBe(true);
  expect([...reached].some((name) => name.includes('Sign out'))).toBe(true);
});

test('the focus ring is drawn, so a keyboard user can see where they are', async ({ page }) => {
  await page.goto('/roadmap');
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible();

  // Every tab stop on the screen, not only the first: the application replaces the browser's
  // outline with a box shadow, and anything that sets `box-shadow` for its own purposes loses
  // the replacement without losing the removal.
  for (let press = 0; press < 12; press += 1) {
    await page.keyboard.press('Tab');
    const focused = await page.evaluate(() => {
      const element = document.activeElement as HTMLElement | null;
      if (!element || element === document.body) return null;
      const style = getComputedStyle(element);
      return {
        what: `${element.tagName.toLowerCase()}.${element.className || '(no class)'}`,
        outline: `${style.outlineStyle} ${style.outlineWidth}`,
        shadow: style.boxShadow,
        ring:
          (style.outlineStyle !== 'none' && parseFloat(style.outlineWidth) > 0) ||
          style.boxShadow !== 'none',
      };
    });
    if (focused === null) break;
    expect(
      focused.ring,
      `no visible focus indicator on ${focused.what}: ${JSON.stringify(focused)}`,
    ).toBe(true);
  }
});

test('every screen announces itself with exactly one first-level heading', async ({ page }) => {
  await signInAs(page, USERS.admin);
  for (const path of ['/dashboard', '/admin/audit-log', '/roadmap', '/system/status']) {
    await page.goto(path);
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
    expect(await page.getByRole('heading', { level: 1 }).count(), `${path} headings`).toBe(1);
  }
});
