// Small building blocks shared by the form schemas (tdrs/T007). Forms give instant feedback;
// the API is the guard, and its 422 messages are shown under the same fields.
import { z } from "zod";

export const requiredText = (label: string, max: number) =>
  z
    .string()
    .trim()
    .min(1, `${label} is required.`)
    .max(max, `${label}: use ${max} characters or fewer.`);

export const isoDate = (label: string) =>
  z.string().regex(/^\d{4}-\d{2}-\d{2}$/u, `${label} is required.`);

/**
 * A light phone check only (tasks/T011 step 3): digits, spaces, "+" and "-", 8 to 20 characters.
 * The backend decides whether the number is valid (phonenumbers, region EG) and saves it as
 * E.164; its message is shown under the field.
 */
export const phone = (label: string) =>
  z
    .string()
    .trim()
    .min(1, `${label} is required.`)
    .regex(/^[0-9+\-\s]{8,20}$/u, "Enter a phone number using digits, spaces, + or -.");
