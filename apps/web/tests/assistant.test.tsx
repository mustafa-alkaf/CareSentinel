import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QuestionCard } from '../src/features/assistant/components/QuestionCard';
import { TriageDecision } from '../src/features/assistant/components/TriageDecision';
import { provenance, reasonText, WITHHELD_LABEL } from '../src/features/assistant/labels';
import type { Triage } from '../src/features/assistant/types';
import type { RedFlags } from '../src/features/record/types';

const symptom = {
  key: 'symptom:chest_pain',
  text: 'Do you have pain in your chest right now?',
  level: 'emergency' as const,
  rule_ids: ['rf-cardiac-chest-pain'],
  kind: 'symptom' as const,
};

const measurement = {
  key: 'observation:respiratory_rate',
  text: 'Respiratory rate, breaths per minute',
  level: 'urgent' as const,
  rule_ids: ['rf-news2-respiratory'],
  kind: 'observation' as const,
};

const flags: RedFlags = {
  ruleset_version: '2026.12',
  level: null,
  summary: 'No red flag has fired.',
  fired: [],
  unanswered: [],
  questions: [],
  notice: 'A teaching system.',
};

const triage: Triage = {
  assessment_id: '0f8b1d2e-0000-4000-8000-000000000000',
  level: 'urgent',
  decided_by: 'red_flag',
  summary: 'One urgent rule fired.',
  explanation: {
    text: 'Chest pain with sweating needs assessment within the day.',
    written_by_model: true,
    withheld: null,
    citations: [
      {
        reference: 'guideline:chest-pain#1',
        kind: 'guideline',
        title: 'Chest pain of recent onset',
        body: 'Assess urgently.',
        citation: 'Chest pain of recent onset — guidelines/chest-pain.md, NICE CG95',
        path: 'guidelines/chest-pain.md',
        source_version: '2016',
        origin: 'NICE',
        tags: ['cardiac'],
      },
    ],
    unsupported_numbers: [],
    support: 0.71,
    needs_review: false,
    warnings: [],
    corpus_version: '2026.12+85580b96',
    backend: 'ollama',
    model: 'llama3.1:8b',
    duration_ms: 812.4,
  },
  red_flags: flags,
  differential: [{ label: 'Angina', probability: 0.42, rank: 1, urgency: 'urgent' }],
  abstained: false,
  safety_netted: false,
  extraction: {
    present: ['chest_pain'],
    denied: [],
    unrecognised: [],
    contradictory: [],
    backend: 'ollama',
    model: 'llama3.1:8b',
  },
  unmapped_symptoms: [],
  unanswered: [],
  history_is_complete: true,
  ruleset_version: '2026.12',
  notice: 'A teaching system.',
};

describe('QuestionCard', () => {
  it('asks a symptom in the reviewed wording, with three answers and the rule behind it', async () => {
    const onAnswer = vi.fn();
    render(
      <QuestionCard question={symptom} asked={3} remaining={7} busy={false} onAnswer={onAnswer} />,
    );

    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent(symptom.text);
    expect(screen.getByText(/rf-cardiac-chest-pain/)).toBeInTheDocument();
    expect(screen.getByText('Question 4')).toBeInTheDocument();
    expect(screen.getByText(/7 questions left/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Not sure' }));
    expect(onAnswer).toHaveBeenCalledWith({ key: symptom.key, answer: 'unsure' });
  });

  it('collects a measurement as a number, and never as a guess', async () => {
    const onAnswer = vi.fn();
    render(
      <QuestionCard
        question={measurement}
        asked={0}
        remaining={10}
        busy={false}
        onAnswer={onAnswer}
      />,
    );

    // Nothing can be submitted until something was actually measured.
    expect(screen.getByRole('button', { name: 'Record' })).toBeDisabled();
    await userEvent.type(screen.getByRole('spinbutton'), '24');
    await userEvent.click(screen.getByRole('button', { name: 'Record' }));
    expect(onAnswer).toHaveBeenCalledWith({ key: measurement.key, value: 24 });

    await userEvent.click(screen.getByRole('button', { name: 'Not measured' }));
    expect(onAnswer).toHaveBeenLastCalledWith({ key: measurement.key, answer: 'unsure' });
  });
});

describe('TriageDecision', () => {
  it('leads with the level and names what decided it', () => {
    render(<TriageDecision triage={triage} />);
    expect(screen.getByRole('heading', { name: /24 hours/ })).toBeInTheDocument();
    expect(screen.getByText(/A red-flag rule set this level/)).toBeInTheDocument();
    expect(screen.getByText('Written by a local model')).toBeInTheDocument();
    expect(screen.getByText('Support 0.71')).toBeInTheDocument();
  });

  it('shows the citation a model answer rests on, with its source', () => {
    render(<TriageDecision triage={triage} />);
    expect(screen.getByText('Chest pain of recent onset')).toBeInTheDocument();
    expect(screen.getByText(/NICE CG95/)).toBeInTheDocument();
    expect(screen.getByText(/llama3\.1:8b via ollama/)).toHaveTextContent('2026.12+85580b96');
  });

  it('says why a model sentence was thrown away rather than leaving a gap', () => {
    render(
      <TriageDecision
        triage={{
          ...triage,
          explanation: {
            ...triage.explanation,
            written_by_model: false,
            withheld: 'disagreed_with_the_decision',
            text: 'Seek assessment within 24 hours.',
          },
        }}
      />,
    );
    expect(screen.getByText('Reviewed wording')).toBeInTheDocument();
    expect(screen.getByText(WITHHELD_LABEL.disagreed_with_the_decision)).toBeInTheDocument();
  });

  it('warns that an unfinished interview can only have been too cautious', () => {
    render(<TriageDecision triage={{ ...triage, history_is_complete: false }} />);
    expect(screen.getByText(/can only have been too low/)).toBeInTheDocument();
  });

  it('announces an emergency, and flags numbers that are in none of the sources', () => {
    render(
      <TriageDecision
        triage={{
          ...triage,
          level: 'emergency',
          explanation: { ...triage.explanation, unsupported_numbers: ['300 mg'] },
        }}
      />,
    );
    expect(screen.getByRole('alert', { name: /Needs help now/ })).toHaveTextContent(
      'One urgent rule fired.',
    );
    expect(screen.getByText(/Not found in any cited source: 300 mg/)).toBeInTheDocument();
  });

  it('calls an abstention what it is, and puts the differential behind a disclosure', async () => {
    render(<TriageDecision triage={{ ...triage, abstained: true }} />);
    expect(screen.getByText(/Not knowing is not reassurance/)).toBeInTheDocument();
    // The candidates are not the answer, so they are not in the headline: they sit behind a
    // toggle that says how many there are.
    await userEvent.click(
      screen.getByRole('button', { name: /What the symptom model considered \(1\)/ }),
    );
    expect(screen.getByText('Angina')).toBeInTheDocument();
    expect(screen.getByText('42%')).toBeInTheDocument();
    expect(screen.getByText(/not a diagnosis/)).toBeInTheDocument();
  });
});

describe('assistant labels', () => {
  it('says plainly when no model wrote the text', () => {
    expect(provenance({ backend: 'stub', model: 'stub', duration_ms: 1.2 })).toBe(
      'no model installed, 1 ms',
    );
    // Nothing was asked: the API returns no backend at all when a check refused the text first.
    expect(provenance({ backend: '', model: '', duration_ms: 0 })).toBe('no model was asked');
  });

  it('never shows a reason as a bare enum value', () => {
    expect(reasonText(WITHHELD_LABEL, 'named_a_dose')).toMatch(/dose/);
    expect(reasonText(WITHHELD_LABEL, 'something_new')).toBe('something new');
  });
});
