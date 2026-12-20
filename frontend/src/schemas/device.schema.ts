// Forms for Device stock (tasks/T006, P009) and installations (tasks/T007, P007). The limits match
// backend/app/schemas/stock_schemas.py and installation_schemas.py; the API still decides.
import { z } from "zod";

import { cairoDateKey } from "@/lib/format";

import { isoDate, phone, requiredText } from "./common";

export const MAX_RECEIPT_BYTES = 10 * 1024 * 1024;

/** P009 and P007: purchase, install, removal and fault dates can't be in the future (Cairo). */
const pastDate = (label: string) =>
  isoDate(label).refine((v) => v <= cairoDateKey(new Date()), `${label} can't be in the future.`);

const optionalText = (label: string, max: number) =>
  z.string().trim().max(max, `${label}: use ${max} characters or fewer.`);

/** "1250", "1,250.50" or empty; at most 2 decimals, never negative (numeric(12,2)). */
const money = z
  .string()
  .trim()
  .transform((v) => v.replace(/,/gu, ""))
  .refine((v) => v === "" || /^\d{1,10}(\.\d{1,2})?$/u.test(v), {
    message: "Enter an amount in EGP like 1250 or 1250.50.",
  });

const receipt = z
  .instanceof(File)
  .refine((f) => f.size <= MAX_RECEIPT_BYTES, "The receipt must be 10 MB or smaller.")
  .refine(
    (f) => f.type === "application/pdf" || f.name.toLowerCase().endsWith(".pdf"),
    "The receipt must be a PDF.",
  )
  .optional();

export const purchaseSchema = z.object({
  purchased_on: pastDate("Purchase date"),
  model: requiredText("Model", 100),
  quantity: z
    .string()
    .trim()
    .regex(/^[1-9]\d{0,8}$/u, "Quantity must be a whole number of 1 or more."),
  bought_by: requiredText("Bought by", 100),
  received_by: requiredText("Received by", 100),
  supplier: optionalText("Supplier", 100),
  total_cost: money,
  receipt,
});
export type PurchaseForm = z.input<typeof purchaseSchema>;

export const registerDeviceSchema = z.object({
  code: requiredText("Device ID", 100),
  serial_number: requiredText("Serial number", 100),
});
export type RegisterDeviceForm = z.infer<typeof registerDeviceSchema>;

export const stockFaultSchema = z.object({
  fault_on: pastDate("Fault date"),
  fault_note: requiredText("What's wrong", 500),
});
export type StockFaultForm = z.infer<typeof stockFaultSchema>;

export const installSchema = z.object({
  device_id: z.string().min(1, "Choose a device."),
  truck_id: z.string().min(1, "Choose a truck."),
  installer_name: requiredText("Installed by", 100),
  installer_phone: phone("Installer phone"),
  installed_on: pastDate("Installation date"),
});
export type InstallForm = z.infer<typeof installSchema>;

export const removeSchema = z.object({
  removed_by_name: requiredText("Removed by", 100),
  removed_by_phone: phone("Phone"),
  removed_on: pastDate("Removal date"),
});
export type RemoveForm = z.infer<typeof removeSchema>;

/** "Report fault" on an installed device: who took it out, when, and what's wrong (P007 rule 7). */
export const reportFaultSchema = z.object({
  removed_by_name: requiredText("Removed by", 100),
  removed_by_phone: phone("Phone"),
  fault_on: pastDate("Fault date"),
  fault_note: requiredText("What's wrong", 500),
});
export type ReportFaultForm = z.infer<typeof reportFaultSchema>;
