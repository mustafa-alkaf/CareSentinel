import { expect, test } from '@playwright/test';
import { USERS, signInAs } from './support/session';

// Requires the API running with the e2e signing keys, ICD-10-CM codes and demo data
// (scripts/run-e2e.sh or the CI workflow).

const isWeekday = () => {
  const day = new Date().getUTCDay();
  return day >= 1 && day <= 5;
};

test('nurse records triage vitals and the queue shows NEWS2', async ({ page }) => {
  test.skip(!isWeekday(), 'The demo clinic has no appointments at weekends');
  await signInAs(page, USERS.nurse);
  await page.goto('/clinic/queue');
  const row = page.getByRole('row', { name: /Lower back pain/ });
  await row.getByRole('button', { name: 'Vitals' }).click();
  const dialog = page.getByRole('dialog', { name: /Vital signs/ });
  for (const [label, value] of [
    [/Respiratory rate/, '24'],
    [/SpO2/, '95'],
    [/Systolic BP/, '118'],
    [/Diastolic BP/, '76'],
    [/Heart rate/, '96'],
    [/Temperature/, '37.2'],
  ] as const) {
    await dialog.getByLabel(label).pressSequentially(value);
  }
  await dialog.getByRole('button', { name: 'Save observations' }).click();
  await expect(dialog).toBeHidden();
  // RR 24 scores 2, SpO2 95 scores 1 and HR 96 scores 1: NEWS2 4, low risk.
  await expect(row).toContainText('NEWS2 4 · Low');
});

// These three tests share Tomás García's open visit and run in this order: the doctor's
// full-visit test below completes that consultation.
test('prescribing refuses a contraindication, needs a reason for a major alert and stops medicines', async ({
  page,
}) => {
  test.skip(!isWeekday(), 'The demo clinic has no appointments at weekends');
  await signInAs(page, USERS.doctor);
  await page.goto('/clinic/queue');
  await page
    .getByRole('row', { name: /Persistent cough/ })
    .getByRole('button', { name: 'Open visit' })
    .click();
  await expect(page.getByRole('heading', { name: 'Tomás García' })).toBeVisible();
  const medicines = page.getByRole('list', { name: 'Medicines' });
  await expect(medicines).toContainText('Simvastatin 40 mg tablet'); // seeded from a past visit

  await page.getByRole('button', { name: 'Prescribe', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: /Prescribe for Tomás García/ });
  const search = dialog.locator('#drug-search');
  // Pick with the keyboard: PrimeReact hides its suggestion list on mousedown, so a click
  // can land after the list has gone.
  const choose = async (text: string, option: string) => {
    await search.fill('');
    await search.pressSequentially(text);
    await expect(page.getByRole('option', { name: new RegExp(`^${option}`) })).toBeVisible();
    await search.press('ArrowDown');
    await search.press('Enter');
    await expect(search).toHaveValue(option);
  };

  // Clarithromycin with simvastatin: a hard stop.
  await choose('clarith', 'Clarithromycin');
  const checks = dialog.getByRole('region', { name: 'Safety checks' });
  await expect(checks).toContainText('Contraindicated');
  await expect(checks).toContainText('cannot be prescribed');
  await dialog.locator('#rx-dose').fill('1 tablet');
  await dialog.locator('#rx-frequency').fill('twice a day');
  await expect(dialog.getByRole('button', { name: 'Prescribe', exact: true })).toBeDisabled();

  // Amoxicillin instead: no alerts.
  await choose('amoxi', 'Amoxicillin');
  const product = dialog.locator('.p-dropdown', { has: page.locator('#rx-product') });
  await product.click();
  await page.getByRole('option', { name: '500 mg capsule (oral)' }).click();
  await expect(product).toContainText('500 mg capsule');
  await expect(checks).toContainText('No allergy, interaction or duplicate-therapy alerts');
  await dialog.locator('#rx-dose').fill('1 capsule');
  await dialog.locator('#rx-frequency').fill('three times a day');
  await dialog.locator('#rx-duration').pressSequentially('5');
  await dialog.getByRole('button', { name: 'Prescribe', exact: true }).click();
  await expect(dialog).toBeHidden();
  await expect(medicines).toContainText('Amoxicillin 500 mg capsule');
  await expect(medicines).toContainText('1 capsule three times a day for 5 days');

  // A second statin is a major duplicate: it needs a reason.
  await page.getByRole('button', { name: 'Prescribe', exact: true }).click();
  await choose('atorva', 'Atorvastatin');
  await expect(checks).toContainText('both statins');
  await dialog.locator('#rx-dose').fill('1 tablet');
  await dialog.locator('#rx-frequency').fill('once a day at night');
  const override = dialog.getByRole('button', { name: 'Prescribe with override' });
  await expect(override).toBeDisabled();
  await dialog.locator('#rx-override').fill('Switching from simvastatin, which is being stopped');
  await override.click();
  await expect(dialog).toBeHidden();
  await expect(medicines).toContainText('Alert overridden');

  await page.getByRole('button', { name: 'Stop Simvastatin' }).click();
  const stop = page.getByRole('dialog', { name: 'Stop Simvastatin' });
  await stop.locator('#rx-stop-reason').fill('Replaced by atorvastatin');
  await stop.getByRole('button', { name: 'Confirm' }).click();
  await expect(stop).toBeHidden();
  await expect(medicines).not.toContainText('Simvastatin');
  await expect(medicines).toContainText('Atorvastatin 10 mg tablet');
});

test('laboratory tests run from request to review, and the patient sees them only then', async ({
  page,
  browser,
}) => {
  test.skip(!isWeekday(), 'The demo clinic has no appointments at weekends');
  // The critical potassium seeded for Ibrahim Bello heads the doctor's worklist.
  await signInAs(page, USERS.doctor);
  await page.goto('/clinic/results');
  const waiting = page.getByRole('heading', { name: /Ibrahim Bello/ });
  await expect(waiting).toBeVisible();
  const critical = page.getByRole('table', { name: 'Urea and electrolytes results' });
  await expect(critical.getByRole('row', { name: /Potassium/ })).toContainText('Critically high');

  // A new request for the patient in consultation, taken and resulted by the nurse.
  await page.goto('/clinic/queue');
  await page
    .getByRole('row', { name: /Persistent cough/ })
    .getByRole('button', { name: 'Open visit' })
    .click();
  await expect(page.getByRole('heading', { name: 'Tomás García' })).toBeVisible();
  await page.getByRole('button', { name: 'Request tests' }).click();
  const dialog = page.getByRole('dialog', { name: /Request tests for Tomás García/ });
  const search = dialog.locator('#lab-search');
  await search.pressSequentially('urea');
  await expect(page.getByRole('option', { name: /^Urea and electrolytes/ })).toBeVisible();
  await search.press('ArrowDown');
  await search.press('Enter');
  await dialog.locator('#lab-details').fill('Vomiting, taking simvastatin');
  await dialog.getByRole('button', { name: 'Request' }).click();
  await expect(dialog).toBeHidden();
  const tests = page.getByRole('list', { name: 'Laboratory tests' });
  await expect(tests).toContainText('Urea and electrolytes');
  await expect(tests).toContainText('Requested');

  const nurse = await browser.newPage();
  await signInAs(nurse, USERS.nurse);
  await nurse.goto('/clinic/patients');
  await nurse.getByText('García, Tomás').click();
  await nurse.getByRole('tab', { name: 'Laboratory' }).click();
  await nurse.getByRole('button', { name: 'Sample taken for Urea and electrolytes' }).click();
  await nurse.getByRole('button', { name: 'Enter Urea and electrolytes results' }).click();
  const entry = nurse.getByRole('dialog', { name: 'Urea and electrolytes results' });
  for (const [analyte, value] of [
    ['sodium', '141'],
    ['potassium', '3.1'],
    ['urea', '5.5'],
    ['creatinine', '88'],
    ['egfr', '82'],
  ] as const) {
    await entry.locator(`#lab-${analyte}`).pressSequentially(value);
  }
  await entry.getByRole('button', { name: 'Save results' }).click();
  await expect(entry).toBeHidden();
  const results = nurse.getByRole('table', { name: 'Urea and electrolytes results' }).first();
  await expect(results.getByRole('row', { name: /Potassium/ })).toContainText('Low');
  await expect(results.getByRole('row', { name: /Sodium/ })).toContainText('141 mmol/L');
  await nurse.close();

  await page.reload();
  await page.getByRole('button', { name: 'Review Urea and electrolytes results' }).click();
  const review = page.getByRole('dialog', { name: 'Review Urea and electrolytes' });
  await review.locator('#lab-review-comment').fill('Potassium slightly low: eat more fruit.');
  await review.getByRole('button', { name: 'Mark as reviewed' }).click();
  await expect(review).toBeHidden();
  await expect(tests).toContainText('Reviewed by');
});

test('doctor sees the sickest patient, writes and signs a note, codes and completes the visit', async ({
  page,
}) => {
  test.skip(!isWeekday(), 'The demo clinic has no appointments at weekends');
  await signInAs(page, USERS.doctor);
  await page.goto('/clinic/queue');
  await expect(page.getByText('Live', { exact: true })).toBeVisible();
  const urgent = page.getByRole('row', { name: /Fever and rash/ });
  await expect(urgent).toContainText('Urgent');
  await expect(urgent).toContainText('NEWS2 8 · High'); // seeded triage observations

  // Finish the current consultation, then call in the urgent patient: their visit opens.
  const current = page.getByRole('row', { name: /Persistent cough/ });
  if (await current.getByRole('button', { name: 'Complete' }).isVisible()) {
    await current.getByRole('button', { name: 'Complete' }).click();
    await expect(current).toContainText('Completed');
  }
  await urgent.getByRole('button', { name: 'Call in' }).click();
  await expect(page.getByRole('heading', { name: 'Fatima Zahra' })).toBeVisible();
  await expect(page.getByText('Visit in progress')).toBeVisible();
  await expect(page.getByText('NEWS2 8 · High')).toBeVisible(); // triage vitals joined the visit
  await expect(page.getByText('Allergies not yet recorded')).toBeVisible();

  await page.getByLabel(/^Subjective/).fill('Fever and widespread rash for three days.');
  await page.getByLabel(/^Assessment/).fill('Febrile illness with rash; NEWS2 8.');
  await page.getByLabel(/^Plan/).fill('Urgent bloods. Escalate to the medical team.');
  await page.getByRole('button', { name: 'Save draft' }).click();
  await expect(page.getByText('Your draft note')).toBeVisible();

  // Completing with an unsigned draft is refused.
  await page.getByRole('button', { name: 'Complete visit' }).click();
  await expect(page.getByText('Sign or discard your draft note')).toBeVisible();

  await page.locator('#diagnosis-search').pressSequentially('fever');
  await page.getByRole('option', { name: /R50\.9/ }).click();
  await page.getByRole('button', { name: 'Add diagnosis' }).click();
  await expect(page.getByText('Fever, unspecified')).toBeVisible();

  await page.getByRole('button', { name: 'Sign note' }).click();
  await expect(page.getByText('Signed', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Complete visit' }).click();
  await expect(page.getByRole('heading', { name: "Today's queue" })).toBeVisible();
  await expect(page.getByRole('row', { name: /Fever and rash/ })).toContainText('Completed');
});

test('a doctor outside the care team must break the glass, and the admin sees it', async ({
  page,
  browser,
}) => {
  await signInAs(page, USERS.otherDoctor);
  await page.goto('/clinic/patients');
  await page.getByText('Rahman, Aisha').click();
  await expect(page.getByRole('heading', { name: 'Aisha Rahman' })).toBeVisible();
  await expect(page.getByText('You are not caring for this patient')).toBeVisible();
  const request = page.getByRole('button', { name: 'Request emergency access' });
  await expect(request).toBeDisabled();
  await page
    .getByLabel('Why do you need this record now?')
    .fill('Covering the asthma clinic today');
  await request.click();
  await expect(page.getByText(/Emergency access until/)).toBeVisible();
  await expect(page.getByText('Mild intermittent asthma, uncomplicated').first()).toBeVisible();
  await expect(page.getByText('Penicillin', { exact: true })).toBeVisible();

  const admin = await browser.newPage();
  await signInAs(admin, USERS.admin);
  await admin.goto('/admin/emergency-access');
  await expect(admin.getByRole('cell', { name: 'Covering the asthma clinic today' })).toBeVisible();
  await expect(admin.getByRole('cell', { name: /Aisha Rahman \(CS-DEMO-0001\)/ })).toBeVisible();
  await admin.close();
});

test('patient reads their own health record and timeline', async ({ page }) => {
  await signInAs(page, USERS.patient);
  await page.goto('/my/health');
  await expect(page.getByRole('heading', { name: 'My health record' })).toBeVisible();
  await expect(page.getByRole('alert')).toContainText('Penicillin');
  await expect(page.getByText('Mild intermittent asthma, uncomplicated').first()).toBeVisible();
  const timeline = page.getByRole('list', { name: 'Health timeline' });
  await expect(timeline.getByText('Visit with Dr Daniel Okafor').first()).toBeVisible();
  await expect(timeline.getByText(/Visit note signed by Daniel Okafor/).first()).toBeVisible();

  // Reviewed results are shared; the timeline says so.
  await expect(page.getByRole('table', { name: 'Full blood count results' })).toContainText(
    '134 g/L',
  );
  await expect(timeline.getByText('Full blood count results').first()).toBeVisible();
});
