import { expect, test, type Page } from '@playwright/test';
import { USERS, signInAs } from './support/session';

// Requires the API running with the e2e signing keys and demo data; see the repository README.

/** PrimeReact dropdowns hide the real input behind a styled label: click the component itself. */
const dropdown = (page: Page, inputId: string) =>
  page.locator('.p-dropdown', { has: page.locator(`#${inputId}`) });

const isWeekday = () => {
  const day = new Date().getUTCDay();
  return day >= 1 && day <= 5;
};

test('receptionist registers a patient and books an appointment', async ({ page }) => {
  await signInAs(page, USERS.reception);
  await page.goto('/clinic/patients');
  await expect(page.getByRole('heading', { name: 'Patients' })).toBeVisible();
  await expect(page.getByText('Lucas Silva')).toBeVisible();

  const family = `Tester${Date.now()}`;
  await page.getByRole('button', { name: 'Register patient' }).click();
  await page.getByLabel('First name').fill('Playwright');
  await page.getByLabel('Last name').fill(family);
  await page.getByRole('button', { name: 'Register', exact: true }).click();
  await expect(page.getByRole('heading', { name: `Playwright ${family}` })).toBeVisible();
  await expect(page.getByText(/^CS-[0-9A-Z]{4}-[0-9A-Z]{4}$/)).toBeVisible();

  await dropdown(page, 'booking-department').click();
  await page.getByRole('option', { name: 'General Medicine' }).click();
  await dropdown(page, 'booking-practitioner').click();
  await page.getByRole('option', { name: 'Dr Daniel Okafor' }).click();
  // Pick the next weekday at least two days ahead, so free slots exist whatever time the test runs.
  const target = new Date();
  target.setDate(target.getDate() + 2);
  while (target.getDay() === 0 || target.getDay() === 6) target.setDate(target.getDate() + 1);
  await page.locator('#booking-date').fill(
    target
      .toLocaleDateString('en-GB', {
        weekday: 'short',
        day: 'numeric',
        month: 'short',
        year: 'numeric',
      })
      .replace(',', ''),
  );
  await page.keyboard.press('Escape');
  const firstSlot = page.locator('.slot-list button').first();
  await expect(firstSlot).toBeVisible();
  await firstSlot.click();
  await page.getByLabel('Reason for visit (optional)').fill('Follow-up');
  await page.getByRole('button', { name: /^Book / }).click();
  await expect(page.getByRole('cell', { name: 'Follow-up' })).toBeVisible();
  await expect(page.getByRole('cell', { name: 'Booked' })).toBeVisible();
});

test('patient sees their own linked record and booking page', async ({ page }) => {
  await signInAs(page, USERS.patient);
  await page.goto('/my/profile');
  await expect(page.getByRole('heading', { name: 'My profile' })).toBeVisible();
  await expect(page.getByText('CS-DEMO-0001')).toBeVisible(); // linked by verified email
  await page.getByRole('link', { name: 'My appointments' }).click();
  await expect(page.getByText('Book an appointment')).toBeVisible();
  await expect(page.getByRole('link', { name: 'Patients' })).toHaveCount(0);
});

test('doctor runs the live queue', async ({ page }) => {
  test.skip(!isWeekday(), 'The demo clinic has no appointments at weekends');
  await signInAs(page, USERS.doctor);
  await page.goto('/clinic/queue');
  await expect(page.getByRole('heading', { name: "Today's queue" })).toBeVisible();
  await expect(page.getByText('Live', { exact: true })).toBeVisible();
  const urgent = page.getByRole('row', { name: /Fever and rash/ });
  await expect(urgent).toContainText('Urgent');
  // Finish the current consultation, then call in the next (urgent) patient.
  const current = page.getByRole('row', { name: /Persistent cough/ });
  if (await current.getByRole('button', { name: 'Complete' }).isVisible()) {
    await current.getByRole('button', { name: 'Complete' }).click();
    await expect(current).toContainText('Completed');
  }
  await urgent.getByRole('button', { name: 'Call in' }).click();
  await expect(urgent).toContainText('With doctor');
});

test('clinic admin sees patient record access in the audit log', async ({ page }) => {
  await signInAs(page, USERS.admin);
  await page.goto('/clinic/patients');
  await page.getByText('Rahman, Aisha').click();
  await expect(page.getByRole('heading', { name: 'Aisha Rahman' })).toBeVisible();
  await page.getByRole('link', { name: 'Audit log' }).click();
  await expect(
    page.getByRole('cell', { name: 'GET /api/v1/patients/{patient_id}' }).first(),
  ).toBeVisible();
});
