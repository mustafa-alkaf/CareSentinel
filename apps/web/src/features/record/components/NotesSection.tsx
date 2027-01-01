import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Button } from 'primereact/button';
import { InputTextarea } from 'primereact/inputtextarea';
import { Message } from 'primereact/message';
import { Tag } from 'primereact/tag';
import { errorMessage } from '../../../services/api';
import { formatDateTime } from '../../clinic/time';
import { addAddendum, createNote, discardNote, saveNote, signNote } from '../api';
import { NOTE_SECTIONS } from '../labels';
import type { Note, NoteInput } from '../types';

const EMPTY: NoteInput = { subjective: '', objective: '', assessment: '', plan: '' };

type Props = {
  encounterId: string;
  notes: Note[];
  currentUserId: string;
  open: boolean;
  timeZone: string;
  onChange: () => void;
  /**
   * Sections handed over from the scribe, with a token that changes each time one is handed over
   * so the editor remounts and picks it up. Nothing here has been saved.
   */
  prefill?: { values: NoteInput; token: number } | null;
};

function SignedNote({
  note,
  addenda,
  encounterId,
  timeZone,
  onChange,
}: {
  note: Note;
  addenda: Note[];
  encounterId: string;
  timeZone: string;
  onChange: () => void;
}) {
  const [text, setText] = useState('');
  const [adding, setAdding] = useState(false);
  const add = useMutation({
    mutationFn: () => addAddendum(encounterId, note.id, text),
    onSuccess: () => {
      setText('');
      setAdding(false);
      onChange();
    },
  });
  return (
    <article className="note">
      <header>
        <strong>{note.author_name}</strong> <Tag value="Signed" severity="success" />{' '}
        <span className="muted small">{formatDateTime(note.signed_at!, timeZone)}</span>
      </header>
      <dl className="soap">
        {NOTE_SECTIONS.map((s) =>
          note[s.key] ? (
            <div key={s.key}>
              <dt>{s.label}</dt>
              <dd>{note[s.key]}</dd>
            </div>
          ) : null,
        )}
      </dl>
      {addenda.map((a) => (
        <div key={a.id} className="addendum">
          <span className="small">
            <strong>Addendum</strong> by {a.author_name}, {formatDateTime(a.signed_at!, timeZone)}
          </span>
          <p>{a.body}</p>
        </div>
      ))}
      {adding ? (
        <div className="stack">
          <InputTextarea
            aria-label="Addendum"
            rows={2}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <div className="row-actions">
            <Button label="Cancel" size="small" text onClick={() => setAdding(false)} />
            <Button
              label="Sign addendum"
              size="small"
              disabled={text.trim().length < 3}
              loading={add.isPending}
              onClick={() => add.mutate()}
            />
          </div>
          {add.isError && <Message severity="error" text={errorMessage(add.error)} />}
        </div>
      ) : (
        <Button
          label="Add addendum"
          icon="pi pi-plus"
          size="small"
          text
          onClick={() => setAdding(true)}
        />
      )}
    </article>
  );
}

/** Fills only the sections that are still empty: what the doctor has written stays theirs. */
function filled(current: NoteInput, offered: NoteInput): NoteInput {
  const merged = { ...current };
  for (const section of NOTE_SECTIONS) {
    if (!merged[section.key]?.trim()) merged[section.key] = offered[section.key] ?? '';
  }
  return merged;
}

function DraftEditor({
  encounterId,
  draft,
  prefill,
  onChange,
}: {
  encounterId: string;
  draft: Note | null;
  prefill?: NoteInput | null;
  onChange: () => void;
}) {
  const [values, setValues] = useState<NoteInput>(() => {
    const saved = draft
      ? {
          subjective: draft.subjective ?? '',
          objective: draft.objective ?? '',
          assessment: draft.assessment ?? '',
          plan: draft.plan ?? '',
        }
      : EMPTY;
    return prefill ? filled(saved, prefill) : saved;
  });
  const save = useMutation({
    mutationFn: async () =>
      draft ? saveNote(encounterId, draft.id, values) : createNote(encounterId, values),
    onSuccess: onChange,
  });
  const sign = useMutation({
    mutationFn: async () => {
      const saved = draft
        ? await saveNote(encounterId, draft.id, values)
        : await createNote(encounterId, values);
      return signNote(encounterId, saved.id);
    },
    onSuccess: () => {
      setValues(EMPTY);
      onChange();
    },
  });
  const discard = useMutation({
    mutationFn: () => discardNote(encounterId, draft!.id),
    onSuccess: () => {
      setValues(EMPTY);
      onChange();
    },
  });
  const empty = Object.values(values).every((v) => !v?.trim());
  const error = save.error ?? sign.error ?? discard.error;
  return (
    <div className="note note--draft">
      <header>
        <strong>{draft ? 'Your draft note' : 'New note'}</strong>{' '}
        {draft && <Tag value="Draft" severity="warning" />}
      </header>
      {NOTE_SECTIONS.map((s) => (
        <div key={s.key} className="stack">
          <label htmlFor={`note-${s.key}`}>
            {s.label} <span className="muted small">{s.hint}</span>
          </label>
          <InputTextarea
            id={`note-${s.key}`}
            rows={s.key === 'plan' || s.key === 'subjective' ? 3 : 2}
            autoResize
            value={values[s.key] ?? ''}
            onChange={(e) => setValues((current) => ({ ...current, [s.key]: e.target.value }))}
          />
        </div>
      ))}
      <div className="row-actions">
        <Button
          label="Save draft"
          icon="pi pi-save"
          size="small"
          outlined
          disabled={empty}
          loading={save.isPending}
          onClick={() => save.mutate()}
        />
        <Button
          label="Sign note"
          icon="pi pi-verified"
          size="small"
          disabled={empty}
          loading={sign.isPending}
          onClick={() => sign.mutate()}
        />
        {draft && (
          <Button
            label="Discard draft"
            size="small"
            severity="danger"
            text
            loading={discard.isPending}
            onClick={() => discard.mutate()}
          />
        )}
      </div>
      <p className="muted small">
        Signed notes cannot be edited. Corrections are added as addenda.
      </p>
      {error && <Message severity="error" text={errorMessage(error)} />}
    </div>
  );
}

export function NotesSection({
  encounterId,
  notes,
  currentUserId,
  open,
  timeZone,
  onChange,
  prefill,
}: Props) {
  const progress = notes.filter((n) => n.kind === 'progress');
  const signed = progress.filter((n) => n.status === 'signed');
  const draft = progress.find((n) => n.status === 'draft' && n.author_user_id === currentUserId);
  const addendaFor = (id: string) => notes.filter((n) => n.amends_note_id === id);
  return (
    <div className="stack">
      {signed.map((note) => (
        <SignedNote
          key={note.id}
          note={note}
          addenda={addendaFor(note.id)}
          encounterId={encounterId}
          timeZone={timeZone}
          onChange={onChange}
        />
      ))}
      {signed.length === 0 && !open && (
        <p className="muted">No notes were signed for this visit.</p>
      )}
      {(open || draft) && (
        <DraftEditor
          key={`${draft?.id ?? 'new'}:${prefill?.token ?? 0}`}
          encounterId={encounterId}
          draft={draft ?? null}
          prefill={prefill?.values ?? null}
          onChange={onChange}
        />
      )}
    </div>
  );
}
