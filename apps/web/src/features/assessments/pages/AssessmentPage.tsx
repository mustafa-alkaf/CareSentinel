import { zodResolver } from '@hookform/resolvers/zod';
import { useMutation } from '@tanstack/react-query';
import { Button } from 'primereact/button';
import { Checkbox } from 'primereact/checkbox';
import { Chips } from 'primereact/chips';
import { Message } from 'primereact/message';
import { Tag } from 'primereact/tag';
import { useForm, Controller } from 'react-hook-form';
import { useLocation, useNavigate } from 'react-router-dom';
import { z } from 'zod';
import { predictAssessment } from '../api/assessments';
import { errorMessage } from '../../../services/api';
const schema = z.object({
  symptoms: z.array(z.string()).min(1, 'Enter at least one symptom'),
  ack: z.literal(true, { error: 'Acknowledge the medical disclaimer' }),
});
type Form = z.infer<typeof schema>;
function sessionId() {
  const key = 'healthcare-anonymous-session';
  let value = localStorage.getItem(key);
  if (!value) {
    value = crypto.randomUUID();
    localStorage.setItem(key, value);
  }
  return value;
}
export default function AssessmentPage() {
  const nav = useNavigate();
  // A result that said "not enough information" sends the findings back here rather than making
  // the person retype them, so the follow-up questions it listed can actually be answered.
  const carried = (useLocation().state as { symptoms?: string[] } | null)?.symptoms;
  const {
    control,
    handleSubmit,
    reset,
    formState: { errors },
    setValue,
  } = useForm<Form>({
    resolver: zodResolver(schema),
    defaultValues: { symptoms: carried ?? [], ack: false as true },
  });
  const mutation = useMutation({
    mutationFn: (values: Form) => predictAssessment(values.symptoms, sessionId()),
    onSuccess: (r) => nav(`/symptom-assessment/results/${r.assessment_id}`),
  });
  const speech = () => {
    const C = (
      window as unknown as {
        webkitSpeechRecognition?: new () => {
          start(): void;
          onresult: (e: { results: ArrayLike<{ 0: { transcript: string } }> }) => void;
        };
      }
    ).webkitSpeechRecognition;
    if (!C) {
      alert('Speech recognition is unavailable in this browser.');
      return;
    }
    const r = new C();
    r.onresult = (e) =>
      setValue(
        'symptoms',
        e.results[0][0].transcript.split(',').map((x) => x.trim()),
      );
    r.start();
  };
  return (
    <>
      <div className="page-heading">
        <h1>Symptom Assessment</h1>
        <Tag value="Educational research use" severity="info" />
      </div>
      <Message
        severity="warn"
        text="This model does not provide a diagnosis. Medication information is not a prescription. Seek professional and emergency care when appropriate."
      />
      <form onSubmit={handleSubmit((v) => mutation.mutate(v))}>
        <label htmlFor="symptoms">Symptoms</label>
        <Controller
          name="symptoms"
          control={control}
          render={({ field }) => (
            <Chips
              id="symptoms"
              value={field.value}
              onChange={(e) => field.onChange(e.value ?? [])}
              separator=","
              placeholder="Type a symptom and press Enter"
              // The <label> above names the wrapper, which is not the field the user types in.
              pt={{ input: { 'aria-label': 'Symptoms' } }}
            />
          )}
        />
        {errors.symptoms && <small role="alert">{errors.symptoms.message}</small>}
        <Controller
          name="ack"
          control={control}
          render={({ field }) => (
            <div className="ack">
              <Checkbox
                inputId="ack"
                checked={field.value}
                onChange={(e) => field.onChange(Boolean(e.checked))}
              />
              <label htmlFor="ack">I understand this is educational and not medical advice.</label>
            </div>
          )}
        />
        {errors.ack && <small role="alert">{errors.ack.message}</small>}
        {mutation.isError && <Message severity="error" text={errorMessage(mutation.error)} />}
        <div className="actions">
          <Button type="submit" label="Analyze Symptoms" loading={mutation.isPending} />
          <Button type="button" label="Clear" severity="secondary" onClick={() => reset()} />
          <Button
            type="button"
            label="Use Example"
            outlined
            onClick={() => setValue('symptoms', ['itching', 'skin rash', 'nodal skin eruptions'])}
          />
          <Button type="button" icon="pi pi-microphone" label="Speech input" onClick={speech} />
        </div>
      </form>
    </>
  );
}
