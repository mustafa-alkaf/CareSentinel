import { z } from 'zod';

/** Mirrors the API's validation so mistakes are caught before submitting. */
const optional = z
  .string()
  .trim()
  .max(255)
  .transform((v) => v || null)
  .nullable();

export const patientSchema = z.object({
  given_name: z.string().trim().min(1, 'Enter the first name').max(120),
  family_name: z.string().trim().min(1, 'Enter the last name').max(120),
  date_of_birth: z.date().max(new Date(), 'Date of birth cannot be in the future').nullable(),
  sex_at_birth: z.enum(['female', 'male', 'intersex', 'unknown']).nullable(),
  email: z
    .union([z.literal(''), z.email('Enter a valid email address')])
    .transform((v) => v || null)
    .nullable(),
  phone: optional,
  city: optional,
  postal_code: optional,
  emergency_contact_name: optional,
  emergency_contact_phone: optional,
});

export type PatientFormValues = z.input<typeof patientSchema>;
