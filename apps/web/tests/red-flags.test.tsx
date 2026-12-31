import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { RedFlagPanel } from '../src/features/record/components/RedFlagPanel';
import { URGENCY_LABEL, urgencySeverity } from '../src/features/record/labels';
import type { RedFlags } from '../src/features/record/types';

const hypoxia = {
  id: 'rf-critical-hypoxia',
  title: 'Oxygen saturation below 92% in air',
  level: 'emergency' as const,
  category: 'breathing',
  advice: 'Give oxygen and escalate now.',
  rationale: 'Severe hypoxaemia scores 3 on NEWS2 on its own.',
  source: 'Royal College of Physicians, NEWS2 (2017)',
};

const flags: RedFlags = {
  ruleset_version: '2026.12',
  level: 'emergency',
  summary: 'One emergency rule has fired.',
  fired: [hypoxia],
  unanswered: [],
  questions: [],
  notice: 'A teaching system. It does not replace clinical judgement.',
};

const quiet: RedFlags = {
  ...flags,
  level: null,
  summary: 'No red flag has fired on the observations recorded so far.',
  fired: [],
  unanswered: [{ ...hypoxia, id: 'rf-sepsis', title: 'Possible sepsis' }],
  questions: [
    { key: 'symptom:chest_pain', text: 'Any chest pain?', level: 'emergency' },
    { key: 'symptom:breathlessness', text: 'Any breathlessness?', level: 'urgent' },
  ],
};

describe('urgency labels', () => {
  it('ranks the four levels by how loudly they should be shown', () => {
    expect(urgencySeverity('emergency')).toBe('danger');
    expect(urgencySeverity('urgent')).toBe('warning');
    expect(urgencySeverity('soon')).toBe('info');
    expect(urgencySeverity('routine')).toBe('success');
  });

  it('says what each level means rather than naming it', () => {
    expect(URGENCY_LABEL.emergency).toMatch(/now/i);
    expect(URGENCY_LABEL.urgent).toMatch(/24 hours/);
  });
});

describe('RedFlagPanel', () => {
  it('shows nothing until observations have been recorded', () => {
    const { container } = render(<RedFlagPanel flags={null} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('announces a fired emergency rule with its advice and its source', () => {
    render(<RedFlagPanel flags={flags} />);
    const panel = screen.getByRole('alert');
    expect(panel).toHaveTextContent('Oxygen saturation below 92% in air');
    expect(panel).toHaveTextContent('Give oxygen and escalate now.');
    expect(panel).toHaveTextContent('NEWS2 (2017)');
    expect(panel).toHaveTextContent(URGENCY_LABEL.emergency);
    expect(panel.className).toContain('red-flags--raised');
  });

  it('names the rules version and the teaching notice on every visit', () => {
    render(<RedFlagPanel flags={flags} />);
    expect(screen.getByText(/2026\.12/, { selector: 'p' })).toHaveTextContent(
      'does not replace clinical judgement',
    );
  });

  it('turns what is undecided into questions to ask, and does not shout', async () => {
    render(<RedFlagPanel flags={quiet} />);
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByText(/No red flag has fired/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /Still to ask \(2\)/ }));
    expect(screen.getByText('Any chest pain?')).toBeInTheDocument();
    expect(screen.getByText(/One rule cannot be ruled out/)).toHaveTextContent('Possible sepsis');
  });
});
