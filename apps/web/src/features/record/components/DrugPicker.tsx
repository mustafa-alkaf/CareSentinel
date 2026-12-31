import { useState } from 'react';
import { AutoComplete } from 'primereact/autocomplete';
import { searchDrugs } from '../api';
import type { Drug } from '../types';

type Props = { value: Drug | null; onChange: (drug: Drug | null) => void };

/** Search the formulary by name, alternative name (e.g. acetaminophen) or class (e.g. statin). */
export function DrugPicker({ value, onChange }: Props) {
  const [suggestions, setSuggestions] = useState<Drug[]>([]);
  const [text, setText] = useState<string | Drug>(value ?? '');
  // Follow the selection: clearing it from outside clears the box, without a remount.
  const [lastValue, setLastValue] = useState(value);
  if (value !== lastValue) {
    setLastValue(value);
    setText(value ?? '');
  }
  return (
    <AutoComplete
      inputId="drug-search"
      value={text}
      suggestions={suggestions}
      delay={200}
      minLength={2}
      placeholder="Search medicines, e.g. amoxicillin or statin"
      field="name"
      completeMethod={async (event) => {
        try {
          setSuggestions(await searchDrugs(event.query));
        } catch {
          setSuggestions([]);
        }
      }}
      itemTemplate={(drug: Drug) => (
        <span>
          {drug.name} <span className="muted small">{drug.classes.join(', ')}</span>
        </span>
      )}
      onChange={(e) => {
        setText(e.value);
        if (typeof e.value !== 'object' || e.value === null) onChange(null);
      }}
      onSelect={(e) => onChange(e.value as Drug)}
    />
  );
}
