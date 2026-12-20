// Company profile and contracts (tasks/T004, P003, P004).
import { z } from "zod";

import { isoDate, phone, requiredText } from "./common";

// P003 rule 6, P004: a company is saved with both contract dates and all 4 contact fields.
export const companySchema = z.object({
  name: requiredText("Company name", 100),
  contract_signed_on: isoDate("Contract signed date"),
  contract_starts_on: isoDate("Contract start date"),
  contact_name: requiredText("Contact person", 100),
  contact_phone: phone("Contact phone"),
  contact_email: z
    .string()
    .trim()
    .min(1, "Contact email is required.")
    .max(254, "Contact email: use 254 characters or fewer.")
    .pipe(z.email("Enter a valid email address.")),
  contact_address: requiredText("Contact address", 500),
});
export type CompanyForm = z.infer<typeof companySchema>;

// P004: each contract carries its signed PDF (10 MB at most, checked again by the API).
export const MAX_PDF_BYTES = 10 * 1024 * 1024;

const pdfFile = z
  .instanceof(File, { message: "Choose the signed contract PDF." })
  .refine((f) => f.size <= MAX_PDF_BYTES, "The PDF must be 10 MB or smaller.")
  .refine(
    (f) => f.type === "application/pdf" || f.name.toLowerCase().endsWith(".pdf"),
    "Choose a PDF file.",
  );

const contractFields = {
  number: requiredText("Contract number", 100),
  contractor_name: requiredText("Signed by", 100),
  signed_on: isoDate("Signed date"),
  starts_on: isoDate("Start date"),
  ends_on: z.string(),
};

const endsAfterStart = (v: { starts_on: string; ends_on: string }) =>
  !v.ends_on || v.ends_on >= v.starts_on;
const endsMessage = { path: ["ends_on"], message: "The end date can't be before the start date." };

/** Add contract: the PDF is required. */
export const contractSchema = z
  .object({ ...contractFields, file: pdfFile })
  .refine(endsAfterStart, endsMessage);
export type ContractForm = z.infer<typeof contractSchema>;

/** Edit contract: a replacement PDF is optional and keeps the old file as history. */
export const contractEditSchema = z
  .object({ ...contractFields, file: pdfFile.optional() })
  .refine(endsAfterStart, endsMessage);
export type ContractEditForm = z.infer<typeof contractEditSchema>;
