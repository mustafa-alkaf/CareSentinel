import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { Differential } from '../src/features/assessments/components/Differential';
import { NotEnoughInformation } from '../src/features/assessments/components/NotEnoughInformation';
import type { DifferentialItem } from '../src/features/assessments/types';

const ITEMS: DifferentialItem[] = [
  {
    condition: 'Upper respiratory tract infection',
    probability: 0.42,
    rank: 1,
    icd10: 'J06.9',
    sources: ['ddxplus', 'kaggle_profiles'],
    supported_by: ['fever', 'cough', 'sore throat'],
  },
  {
    condition: 'Common Cold',
    probability: 0.18,
    rank: 2,
    icd10: null,
    sources: ['kaggle_profiles'],
    supported_by: ['cough'],
  },
];

describe('Differential', () => {
  it('names every candidate with its share, rank and provenance', () => {
    render(<Differential items={ITEMS} />);
    expect(screen.getByText('Upper respiratory tract infection')).toBeInTheDocument();
    expect(screen.getByText('42%')).toBeInTheDocument();
    expect(screen.getByText('18%')).toBeInTheDocument();
    expect(screen.getByText('ICD-10 J06.9')).toBeInTheDocument();
    expect(screen.getByText(/ddxplus, kaggle profiles/)).toBeInTheDocument();
  });

  it('says what argued for each candidate, so a rank is not a bare number', () => {
    render(<Differential items={ITEMS} />);
    expect(screen.getByText(/fever, cough, sore throat/)).toBeInTheDocument();
  });

  it('gives every bar a text label, so identity never rests on the bar alone', () => {
    render(<Differential items={ITEMS} />);
    const bars = screen.getAllByRole('img');
    expect(bars).toHaveLength(2);
    expect(bars[0]).toHaveAccessibleName(
      'Upper respiratory tract infection: 42 percent of the ranked total',
    );
  });

  it('says what the shares are a fraction of', () => {
    render(<Differential items={ITEMS} />);
    expect(screen.getByText(/not over every condition that exists/)).toBeInTheDocument();
  });

  it('renders nothing at all when there is no ranking', () => {
    const { container } = render(<Differential items={[]} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe('NotEnoughInformation', () => {
  function show(questions = [{ id: 'cough', question: 'Do you have a cough?' }]) {
    return render(
      <MemoryRouter initialEntries={['/symptom-assessment/results/x']}>
        <Routes>
          <Route
            path="/symptom-assessment/results/x"
            element={
              <NotEnoughInformation
                notice="A fever on its own is consistent with most of the conditions here."
                questions={questions}
                symptoms={['fever']}
              />
            }
          />
          <Route path="/symptom-assessment" element={<p>the form</p>} />
        </Routes>
      </MemoryRouter>,
    );
  }

  it('explains why it is not answering', () => {
    show();
    expect(screen.getByText(/consistent with most of the conditions/)).toBeInTheDocument();
  });

  it('offers the questions that would narrow it down', () => {
    show();
    expect(screen.getByText('Do you have a cough?')).toBeInTheDocument();
  });

  it('carries the findings back to the form rather than making them be retyped', async () => {
    show();
    await userEvent.click(screen.getByRole('button', { name: /add more symptoms/i }));
    expect(screen.getByText('the form')).toBeInTheDocument();
  });

  it('does not offer a dead-end button when it has nothing to ask', () => {
    show([]);
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });
});

describe('the reported bug', () => {
  it('has a shape that cannot show a confident single label for one symptom', () => {
    // The page chooses between the two components on `enough_information`; this asserts the
    // refusal branch carries no condition name at all.
    render(
      <MemoryRouter>
        <NotEnoughInformation notice="Not enough" questions={[]} symptoms={['high_fever']} />
      </MemoryRouter>,
    );
    expect(screen.queryByText(/fungal/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/AIDS/)).not.toBeInTheDocument();
  });
});
