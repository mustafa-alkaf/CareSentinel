import { useState } from 'react';
import { AutoComplete } from 'primereact/autocomplete';
import { searchIcd10 } from '../api';
import type { Icd10Code } from '../types';

type Props = { value: Icd10Code | null; onChange: (code: Icd10Code | null) => void };

/** Search ICD-10-CM by code or description; only complete (billable) codes are offered. */
export function Icd10Picker({ value, onChange }: Props) {
  const [suggestions, setSuggestions] = useState<Icd10Code[]>([]);
  const [text, setText] = useState<string | Icd10Code>(value ?? '');
  // Follow the selection: clearing it from outside clears the box, without a remount.
  const [lastValue, setLastValue] = useState(value);
  if (value !== lastValue) {
    setLastValue(value);
    setText(value ?? '');
  }
  return (
    <AutoComplete
      inputId="diagnosis-search"
      value={text}
      suggestions={suggestions}
      delay={250}
      minLength={2}
      placeholder="Search ICD-10-CM, e.g. asthma or J45"
      field="long_description"
      completeMethod={async (event) => {
        try {
          setSuggestions(await searchIcd10(event.query));
        } catch {
          setSuggestions([]);
        }
      }}
      itemTemplate={(code: Icd10Code) => (
        <span>
          <span className="code">{code.code}</span> {code.long_description}
        </span>
      )}
      selectedItemTemplate={(code: Icd10Code) => `${code.code} ${code.long_description}`}
      onChange={(e) => {
        setText(e.value);
        if (typeof e.value !== 'object' || e.value === null) onChange(null);
      }}
      onSelect={(e) => onChange(e.value as Icd10Code)}
    />
  );
}
