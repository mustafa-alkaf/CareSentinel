import { expect, test } from '@playwright/test';

// Requires the API (with seeded data) on :8000; see the repository README.

test('anonymous navigation smoke flow', async ({ page }) => {
  await page.goto('/dashboard');
  await expect(page.getByRole('heading', { name: 'Welcome to CareSentinel' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Audit log' })).toHaveCount(0);
  await page.getByRole('link', { name: 'Symptoms' }).click();
  await page.getByLabel('Search symptoms').fill('itch');
  await page.getByRole('link', { name: 'Conditions' }).click();
  await page.getByRole('link', { name: 'System status' }).click();
  await expect(page.getByRole('heading', { name: 'System status' })).toBeVisible();
});

test('protected pages ask anonymous visitors to sign in', async ({ page }) => {
  await page.goto('/admin/audit-log');
  await expect(page.getByText('Sign in required')).toBeVisible();
});

test('persisted symptom assessment flow', async ({ page }) => {
  await page.goto('/symptom-assessment');
  await page.getByRole('button', { name: 'Use Example' }).click();
  await page.getByLabel('I understand this is educational and not medical advice.').check();
  await page.getByRole('button', { name: 'Analyze Symptoms' }).click();
  await expect(page.getByRole('heading', { name: 'Assessment result' })).toBeVisible();
  // A ranked differential, not a single confident label, and each candidate says what argued
  // for it. The reload proves the ranking is persisted rather than recomputed in the browser.
  const differential = page.getByRole('heading', { name: 'Differential' });
  await expect(differential).toBeVisible();
  await expect(page.getByText(/Supported by/).first()).toBeVisible();
  const leader = await page.locator('.differential-name').first().textContent();
  expect(leader).toBeTruthy();
  await page.reload();
  await expect(differential).toBeVisible();
  await expect(page.locator('.differential-name').first()).toHaveText(leader!);
});

test('one symptom is refused with the questions that would narrow it down', async ({ page }) => {
  // The reported bug: a single "fever" used to come back as a confident, unrelated diagnosis.
  await page.goto('/symptom-assessment');
  const field = page.getByRole('textbox', { name: 'Symptoms' });
  await field.fill('fever');
  await field.press('Enter');
  await page.getByLabel('I understand this is educational and not medical advice.').check();
  await page.getByRole('button', { name: 'Analyze Symptoms' }).click();
  await expect(page.getByRole('heading', { name: 'Assessment result' })).toBeVisible();
  await expect(
    page.getByRole('heading', { name: 'Answering any of these would narrow it down' }),
  ).toBeVisible();
  await expect(page.getByText(/consistent with too much to narrow down/)).toBeVisible();
  // No condition guidance is offered for a condition it declined to name.
  await expect(page.getByRole('button', { name: 'Overview' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Medication information' })).toHaveCount(0);
  // The refusal leads somewhere: the findings come back to the form already entered.
  await page.getByRole('button', { name: 'Add more symptoms' }).click();
  await expect(page.getByRole('heading', { name: 'Symptom Assessment' })).toBeVisible();
  await expect(page.getByText('fever', { exact: true })).toBeVisible();
});
