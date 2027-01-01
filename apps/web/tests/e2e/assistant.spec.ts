import { expect, test, type Page } from '@playwright/test';
import { USERS, signInAs } from './support/session';

// Requires the API running with the e2e signing keys, the demo clinic and a trained symptom model
// (scripts/run-e2e.sh or the CI workflow). With LLM_BACKEND=stub nothing here is written by a
// model, which is the point of half of these assertions: the screen has to say so.

const isWeekday = () => {
  const day = new Date().getUTCDay();
  return day >= 1 && day <= 5;
};

/**
 * Answer every question until the interview stops, yes/no where it asks and "not measured" where
 * it asks for a measurement — an `observation:` question is never answered yes or no, and a
 * patient is asked some of them (the self-reported ones, such as weeks of pregnancy).
 */
async function answerEverything(page: Page, label: 'Yes' | 'No'): Promise<number> {
  const seeResult = page.getByRole('button', { name: 'See the result' });
  const question = page.getByRole('heading', { level: 2 });
  for (let asked = 0; asked < 14; asked += 1) {
    if (await seeResult.isVisible()) return asked;
    const current = await question.textContent();
    const measurement = page.getByRole('spinbutton');
    if (await measurement.isVisible()) {
      await page.getByRole('button', { name: 'Not measured' }).click();
    } else {
      await page.getByRole('button', { name: label, exact: true }).click();
    }
    // The card remounts for each question, so wait for the wording to change or the interview
    // to finish rather than for a button that is about to be replaced.
    await expect
      .poll(async () => (await seeResult.isVisible()) || (await question.textContent()) !== current)
      .toBe(true);
  }
  return 14;
}

async function startInterview(page: Page, complaint: string, age: string): Promise<void> {
  await page.goto('/symptom-interview');
  await page.getByLabel('What is the problem, in your own words?').fill(complaint);
  await page.getByLabel('Age in years (optional)').pressSequentially(age);
  await page.getByLabel(/I understand this is not a diagnosis/).check();
  await page.getByRole('button', { name: 'Start the interview' }).click();
}

test('a patient answers the interview and is told what decided the answer', async ({ page }) => {
  await signInAs(page, USERS.patient);
  await startInterview(page, 'I have had a cough and a mild headache since Tuesday.', '34');

  // The question comes in the wording its rule was reviewed with, and names the rule.
  await expect(page.getByText('Question 1')).toBeVisible();
  await expect(page.getByText(/Asked because of rule/)).toBeVisible();

  await answerEverything(page, 'No');
  await expect(page.getByRole('button', { name: 'See the result' })).toBeVisible();
  await page.getByRole('button', { name: 'See the result' }).click();

  await expect(page.getByRole('heading', { name: 'Your result' })).toBeVisible();
  // No model is installed in the e2e environment, so the words are the reviewed wording and the
  // screen says which they are rather than implying a model wrote them.
  await expect(page.getByText('Reviewed wording', { exact: true })).toBeVisible();
  // The rules' version and teaching notice sit under the decision and under the red flags.
  await expect(page.getByText(/Rules \d/).first()).toBeVisible();
});

test('answering yes to the urgent questions stops the interview and says why', async ({ page }) => {
  await signInAs(page, USERS.patient);
  await startInterview(page, 'Crushing pain in my chest and I am sweating.', '58');

  await answerEverything(page, 'Yes');
  await expect(
    page.getByText(
      /this needs help now|as many questions as this interview asks|Every question the rules had/,
    ),
  ).toBeVisible();

  await page.getByRole('button', { name: 'See the result' }).click();
  await expect(page.getByRole('heading', { name: 'Your result' })).toBeVisible();
  // The interview was cut short, so the screen has to say the history is incomplete.
  await expect(page.getByText(/can only have been too low/)).toBeVisible();
});

test('a patient is not offered the clinician interview', async ({ page }) => {
  await signInAs(page, USERS.patient);
  await page.goto('/symptom-interview');
  await expect(page.getByText('Who is answering?')).toBeHidden();
});

test('the doctor prepares for a visit, asks about the patient and drafts a note', async ({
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

  // Nothing is summarised until it is asked for.
  await page.getByRole('button', { name: 'Prepare for this visit' }).click();
  await expect(page.getByText('No model wrote this')).toBeVisible();
  await expect(page.getByRole('button', { name: /Everything it was shown \(\d+\)/ })).toBeVisible();

  const question = page.getByLabel('Ask about this patient');
  await question.fill('Is anything they take now a problem with ibuprofen?');
  await page.getByRole('button', { name: 'Ask', exact: true }).click();
  // The stub answers nothing, and the screen says which check stopped it.
  await expect(page.getByText('Not answered')).toBeVisible();

  await page.getByRole('button', { name: 'Draft from my notes' }).click();
  const dialog = page.getByRole('dialog', { name: /Draft a note from your notes/ });
  await dialog
    .getByLabel(/Your notes, in your own shorthand/)
    .fill('cough 3/7, no fever, chest clear, prob viral, fluids and review if worse');
  await dialog.getByRole('button', { name: 'Organise into a draft' }).click();
  // With no model installed the notes come back unchanged, labelled as unchanged.
  await expect(dialog.getByText('Your notes, unchanged')).toBeVisible();

  await dialog.getByRole('button', { name: 'Put into my draft note' }).click();
  await expect(dialog).toBeHidden();
  // Handed to the doctor's editor, and saved nowhere until they save it.
  await expect(page.getByLabel(/Subjective/)).toHaveValue(/chest clear, prob viral/);
});
