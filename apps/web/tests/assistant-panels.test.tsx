import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

vi.mock('../src/features/assistant/api', () => ({
  askAboutPatient: vi.fn(),
  getPreVisit: vi.fn(),
  draftNote: vi.fn(),
}));

import { askAboutPatient, draftNote, getPreVisit } from '../src/features/assistant/api';
import { CopilotPanel } from '../src/features/assistant/components/CopilotPanel';
import { PreVisitPanel } from '../src/features/assistant/components/PreVisitPanel';
import { ScribeDialog } from '../src/features/assistant/components/ScribeDialog';
import { NotesSection } from '../src/features/record/components/NotesSection';
import type { CopilotAnswer, DraftNote, PreVisit } from '../src/features/assistant/types';
import type { Note } from '../src/features/record/types';

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const answer: CopilotAnswer = {
  question: 'Is anything they take now a problem with ibuprofen?',
  answer: 'They take ramipril, which ibuprofen can work against [RECORD medication:1].',
  answered: true,
  unanswered: null,
  record: [
    {
      reference: 'medication:1',
      kind: 'medication',
      title: 'Ramipril 5 mg',
      body: '1 tablet once a day, current.',
      record_id: '0f8b1d2e-0000-4000-8000-000000000001',
    },
  ],
  reference: [
    {
      passage: {
        reference: 'interaction:nsaid-acei#1',
        kind: 'interaction',
        title: 'NSAIDs with ACE inhibitors',
        body: 'Renal function can deteriorate.',
        citation: 'NSAIDs with ACE inhibitors — interactions/nsaids.md, BNF',
        path: 'interactions/nsaids.md',
        source_version: '2026',
        origin: 'BNF',
        tags: ['interaction'],
      },
      score: 0.83,
      cosine: 0.71,
      bm25: 4.2,
      vector_rank: 1,
      lexical_rank: 2,
      matched_terms: ['ibuprofen'],
    },
  ],
  shown: ['medication:1', 'interaction:nsaid-acei#1'],
  unsupported_numbers: [],
  support: 0.64,
  needs_review: false,
  warnings: [],
  backend: 'ollama',
  model: 'llama3.1:8b',
  duration_ms: 901,
};

const preVisit: PreVisit = {
  patient_id: '0f8b1d2e-0000-4000-8000-000000000002',
  record: {
    allergies: { status: 'none_known', entries: [], reviewed_at: null, reviewed_by: null },
    problems: [],
    medications: [],
    lab_orders: [],
    latest_vitals: null,
    recent_encounters: [],
  } as unknown as PreVisit['record'],
  red_flags: null,
  note: 'Oxygen saturation was 90% at the last visit [FACT red_flag:1].',
  written_by_model: true,
  unusable: null,
  citations: [
    {
      reference: 'red_flag:1',
      kind: 'red_flag',
      title: 'Oxygen saturation below 92% in air',
      body: 'SpO2 90% recorded on 1 December.',
      record_id: null,
    },
  ],
  shown: [],
  invented_numbers: [],
  support: 0.58,
  needs_review: false,
  warnings: [],
  backend: 'ollama',
  model: 'llama3.1:8b',
  duration_ms: 1200,
};

const drafted: DraftNote = {
  subjective: 'Cough for three days. No fever.',
  objective: 'Chest clear.',
  assessment: 'Probably viral.',
  plan: 'Fluids, review if worse.',
  codes: [{ code: 'J069', description: 'Acute upper respiratory infection', billable: true, rank: 1 }],
  rejected_codes: ['J06'],
  written_by_model: true,
  withheld: null,
  invented_numbers: [],
  notes: 'cough 3/7, no fever, chest clear, prob viral',
  observations: 'Temperature 37.1 °C',
  warnings: [],
  backend: 'ollama',
  model: 'llama3.1:8b',
  duration_ms: 1500,
};

beforeEach(() => vi.mocked(askAboutPatient).mockReset());

describe('CopilotPanel', () => {
  it('labels an answer that rests on the record, and shows both kinds of source', async () => {
    vi.mocked(askAboutPatient).mockResolvedValue(answer);
    render(<CopilotPanel patientId="p1" />, { wrapper });

    await userEvent.type(screen.getByLabelText('Ask about this patient'), 'ibuprofen?');
    await userEvent.click(screen.getByRole('button', { name: 'Ask' }));

    expect(await screen.findByText(/They take ramipril/)).toBeInTheDocument();
    expect(screen.getByText('Rests on this record')).toBeInTheDocument();
    expect(screen.getByText('Support 0.64')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /From this record \(1\)/ })).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /From the reference data \(1\)/ }),
    ).toBeInTheDocument();
    expect(screen.getByText(/llama3\.1:8b via ollama/)).toBeInTheDocument();
    expect(screen.getByText(/has been written to the record/)).toBeInTheDocument();
  });

  it('says which check stopped an answer rather than showing an empty space', async () => {
    vi.mocked(askAboutPatient).mockResolvedValue({
      ...answer,
      answer: '',
      answered: false,
      unanswered: 'not_in_sources',
      record: [],
      reference: [],
    });
    render(<CopilotPanel patientId="p1" />, { wrapper });

    await userEvent.type(screen.getByLabelText('Ask about this patient'), 'anything?');
    await userEvent.click(screen.getByRole('button', { name: 'Ask' }));

    expect(await screen.findByText('Not answered')).toBeInTheDocument();
    expect(screen.getByText(/do not answer this question/)).toBeInTheDocument();
  });
});

describe('PreVisitPanel', () => {
  it('summarises nobody until it is asked to', async () => {
    vi.mocked(getPreVisit).mockResolvedValue(preVisit);
    render(<PreVisitPanel patientId="p1" />, { wrapper });

    expect(getPreVisit).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: 'Prepare for this visit' }));

    expect(await screen.findByText(/Oxygen saturation was 90%/)).toBeInTheDocument();
    expect(getPreVisit).toHaveBeenCalledWith('p1');
    expect(
      screen.getByRole('button', { name: /Records the summary cites \(1\)/ }),
    ).toBeInTheDocument();
  });

  it('shows why there is no note when the draft failed its checks', async () => {
    vi.mocked(getPreVisit).mockResolvedValue({
      ...preVisit,
      note: '',
      unusable: 'invented_a_number',
      invented_numbers: ['88 mmHg'],
    });
    render(<PreVisitPanel patientId="p2" />, { wrapper });

    await userEvent.click(screen.getByRole('button', { name: 'Prepare for this visit' }));
    expect(await screen.findByText(/number that is in no record/)).toBeInTheDocument();
    expect(screen.getByText(/Not found in any cited source: 88 mmHg/)).toBeInTheDocument();
  });
});

describe('ScribeDialog', () => {
  it('hands the four sections over without saving anything', async () => {
    vi.mocked(draftNote).mockResolvedValue(drafted);
    const onUse = vi.fn();
    render(
      <ScribeDialog encounterId="e1" visible onHide={() => {}} onUse={onUse} />,
      { wrapper },
    );

    await userEvent.type(
      screen.getByLabelText(/Your notes, in your own shorthand/),
      'cough 3/7, chest clear',
    );
    await userEvent.click(screen.getByRole('button', { name: 'Organise into a draft' }));

    expect(await screen.findByText('Draft, not saved')).toBeInTheDocument();
    expect(screen.getByText('Chest clear.')).toBeInTheDocument();
    // The code's own description, and the dropped suggestion named rather than hidden.
    expect(screen.getByText('Acute upper respiratory infection')).toBeInTheDocument();
    expect(screen.getByText(/Suggested and dropped/)).toHaveTextContent('J06');

    await userEvent.click(screen.getByRole('button', { name: 'Put into my draft note' }));
    expect(onUse).toHaveBeenCalledWith({
      subjective: drafted.subjective,
      objective: drafted.objective,
      assessment: drafted.assessment,
      plan: drafted.plan,
    });
  });
});

describe('a draft filled from the scribe', () => {
  const draft: Note = {
    id: 'n1',
    kind: 'progress',
    status: 'draft',
    author_user_id: 'u1',
    author_name: 'Dr Okafor',
    subjective: '',
    objective: 'Chest clear, no crackles.',
    assessment: '',
    plan: '',
    body: null,
    amends_note_id: null,
    signed_at: null,
    created_at: '2027-01-01T09:00:00Z',
  } as unknown as Note;

  it('fills only the sections the doctor has not written', () => {
    render(
      <NotesSection
        encounterId="e1"
        notes={[draft]}
        currentUserId="u1"
        open
        timeZone="UTC"
        onChange={() => {}}
        prefill={{
          values: {
            subjective: 'Cough for three days.',
            objective: 'Chest clear.',
            assessment: 'Probably viral.',
            plan: 'Fluids.',
          },
          token: 1,
        }}
      />,
      { wrapper },
    );

    expect(screen.getByLabelText(/Subjective/)).toHaveValue('Cough for three days.');
    // Already written by the doctor: the scribe's wording does not replace it.
    expect(screen.getByLabelText(/Objective/)).toHaveValue('Chest clear, no crackles.');
    expect(screen.getByLabelText(/Plan/)).toHaveValue('Fluids.');
  });
});
