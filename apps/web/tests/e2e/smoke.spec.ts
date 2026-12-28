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
  await expect(page.getByText('Fungal infection', { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByText('Fungal infection', { exact: true })).toBeVisible();
});
