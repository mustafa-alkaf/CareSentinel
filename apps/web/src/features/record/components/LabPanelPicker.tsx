import { useState } from 'react';
import { AutoComplete } from 'primereact/autocomplete';
import { searchLabPanels } from '../api';
import type { LabPanel } from '../types';

type Props = { value: LabPanel | null; onChange: (panel: LabPanel | null) => void };

/** Search the laboratory catalogue by panel name or by any analyte it contains. */
export function LabPanelPicker({ value, onChange }: Props) {
  const [suggestions, setSuggestions] = useState<LabPanel[]>([]);
  const [text, setText] = useState<string | LabPanel>(value ?? '');
  // Follow the selection: clearing it from outside clears the box, without a remount.
  const [lastValue, setLastValue] = useState(value);
  if (value !== lastValue) {
    setLastValue(value);
    setText(value ?? '');
  }
  return (
    <AutoComplete
      inputId="lab-search"
      value={text}
      suggestions={suggestions}
      delay={200}
      minLength={2}
      placeholder="Search tests, e.g. urea or HbA1c"
      field="name"
      completeMethod={async (event) => {
        try {
          setSuggestions(await searchLabPanels(event.query));
        } catch {
          setSuggestions([]);
        }
      }}
      itemTemplate={(panel: LabPanel) => (
        <span>
          {panel.name} <span className="muted small">{panel.specimen}</span>
        </span>
      )}
      onChange={(e) => {
        setText(e.value);
        if (typeof e.value !== 'object' || e.value === null) onChange(null);
      }}
      onSelect={(e) => onChange(e.value as LabPanel)}
    />
  );
}
