import { expect, test } from '@playwright/test';
import { USERS, signInAs } from './support/session';

/**
 * The analyst's screens, against a real API holding the generated surveillance history.
 *
 * What these check is mostly what is *said*: that a withheld count is not shown as a zero, that an
 * alarm is labelled rather than only coloured, and that a triage series cannot be asked for by
 * district. Those are the claims the pillar makes, so those are the ones worth a browser.
 */

test('an analyst reads the series, its withheld counts and the alarms', async ({ page }) => {
  await signInAs(page, USERS.analyst);
  await page.goto('/surveillance');

  await expect(page.getByRole('heading', { name: 'Surveillance' })).toBeVisible();
  await expect(page.getByText(/Nothing here identifies anybody/)).toBeVisible();

  // The chart describes itself for a screen reader, including how much it is not saying.
  const chart = page.getByRole('group', { name: /counts withheld/ });
  await expect(chart).toBeVisible();

  // Every number is reachable without the chart.
  await page.getByRole('button', { name: /Every number, including the withheld ones/ }).click();
  await expect(page.getByLabel(/Every count in the series/)).toBeVisible();

  await expect(page.getByText(/Counted under definitions/)).toBeVisible();
  await expect(page.getByText(/not an outbreak and not a diagnosis/)).toBeVisible();
});

test('the definitions behind the numbers are readable on the page', async ({ page }) => {
  await signInAs(page, USERS.analyst);
  await page.goto('/surveillance');

  await page.getByRole('button', { name: /Syndrome definitions/ }).click();

  await expect(page.getByText('Influenza-like illness').first()).toBeVisible();
  await expect(page.getByText(/From a coded visit: J09/)).toBeVisible();
});

test('the interview stream cannot be broken down by district', async ({ page }) => {
  await signInAs(page, USERS.analyst);
  await page.goto('/surveillance');
  await expect(page.getByText(/Counted under definitions/)).toBeVisible();

  await page.locator('.p-dropdown').nth(1).click();
  await page.getByRole('option', { name: 'Interviews only (early)' }).click();
  await page.locator('.p-dropdown').nth(2).click();
  await page.getByRole('option', { name: 'District' }).click();

  await expect(page.getByText(/nobody has been identified when it is recorded/)).toBeVisible();
});

test('a doctor is not offered surveillance at all', async ({ page }) => {
  await signInAs(page, USERS.doctor);
  await page.goto('/dashboard');

  await expect(page.getByRole('link', { name: 'Surveillance' })).toHaveCount(0);

  await page.goto('/surveillance');
  await expect(page.getByText('Access denied')).toBeVisible();
  await expect(page.getByRole('group', { name: /counts withheld/ })).toHaveCount(0);
});
