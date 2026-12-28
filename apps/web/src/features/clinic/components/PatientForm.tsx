import { zodResolver } from '@hookform/resolvers/zod';
import { Controller, useForm } from 'react-hook-form';
import { Button } from 'primereact/button';
import { Calendar } from 'primereact/calendar';
import { Dropdown } from 'primereact/dropdown';
import { InputText } from 'primereact/inputtext';
import { calendarDate } from '../time';
import { patientSchema, type PatientFormValues } from '../patientSchema';
import type { Patient, PatientInput } from '../types';

type FormValues = PatientFormValues;

const SEX_OPTIONS = [
  { label: 'Female', value: 'female' },
  { label: 'Male', value: 'male' },
  { label: 'Intersex', value: 'intersex' },
  { label: 'Unknown', value: 'unknown' },
];

type Props = {
  initial?: Patient | null;
  /** Patients' own email comes from their verified login and is not editable here. */
  showEmail?: boolean;
  submitLabel: string;
  submitting?: boolean;
  onSubmit: (input: PatientInput) => void;
};

export function PatientForm({
  initial,
  showEmail = true,
  submitLabel,
  submitting,
  onSubmit,
}: Props) {
  const {
    control,
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<FormValues>({
    resolver: zodResolver(patientSchema),
    defaultValues: {
      given_name: initial?.given_name ?? '',
      family_name: initial?.family_name ?? '',
      date_of_birth: initial?.date_of_birth ? new Date(`${initial.date_of_birth}T00:00:00`) : null,
      sex_at_birth: (initial?.sex_at_birth as FormValues['sex_at_birth']) ?? null,
      email: initial?.email ?? '',
      phone: initial?.phone ?? '',
      city: initial?.city ?? '',
      postal_code: initial?.postal_code ?? '',
      emergency_contact_name: initial?.emergency_contact_name ?? '',
      emergency_contact_phone: initial?.emergency_contact_phone ?? '',
    },
  });

  const submit = handleSubmit((values) => {
    const parsed = patientSchema.parse(values);
    const input: PatientInput = {
      ...parsed,
      date_of_birth: parsed.date_of_birth ? calendarDate(parsed.date_of_birth) : null,
    };
    if (!showEmail) delete input.email;
    onSubmit(input);
  });

  const field = (name: keyof FormValues, label: string, type = 'text') => (
    <div>
      <label htmlFor={`patient-${name}`}>{label}</label>
      <InputText
        id={`patient-${name}`}
        type={type}
        {...register(name)}
        invalid={Boolean(errors[name])}
        aria-describedby={errors[name] ? `patient-${name}-error` : undefined}
      />
      {errors[name] && (
        <small id={`patient-${name}-error`} role="alert" className="field-error">
          {String(errors[name]?.message)}
        </small>
      )}
    </div>
  );

  return (
    <form onSubmit={submit} className="form-grid" noValidate>
      {field('given_name', 'First name')}
      {field('family_name', 'Last name')}
      <div>
        <label htmlFor="patient-date_of_birth">Date of birth</label>
        <Controller
          name="date_of_birth"
          control={control}
          render={({ field: f }) => (
            <Calendar
              inputId="patient-date_of_birth"
              value={f.value}
              onChange={(e) => f.onChange(e.value ?? null)}
              maxDate={new Date()}
              dateFormat="d M yy"
              showIcon
              invalid={Boolean(errors.date_of_birth)}
            />
          )}
        />
        {errors.date_of_birth && (
          <small role="alert" className="field-error">
            {errors.date_of_birth.message}
          </small>
        )}
      </div>
      <div>
        <label htmlFor="patient-sex_at_birth">Sex at birth</label>
        <Controller
          name="sex_at_birth"
          control={control}
          render={({ field: f }) => (
            <Dropdown
              inputId="patient-sex_at_birth"
              value={f.value}
              options={SEX_OPTIONS}
              onChange={(e) => f.onChange(e.value)}
              placeholder="Select"
              showClear
            />
          )}
        />
      </div>
      {showEmail && field('email', 'Email', 'email')}
      {field('phone', 'Phone', 'tel')}
      {field('city', 'City')}
      {field('postal_code', 'Postal code')}
      {field('emergency_contact_name', 'Emergency contact')}
      {field('emergency_contact_phone', 'Emergency contact phone', 'tel')}
      <div className="form-actions">
        <Button type="submit" label={submitLabel} icon="pi pi-check" loading={submitting} />
      </div>
    </form>
  );
}
