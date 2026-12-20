// Shipments (tasks/T012, tasks/T013, P008 rules 2, 3 and 12).
import { z } from "zod";

const temp = z
  .string()
  .trim()
  .refine((v) => v === "" || /^-?\d{1,2}(\.\d)?$/u.test(v), "Use at most one decimal, like 5.5.")
  .refine((v) => v === "" || (Number(v) >= -40 && Number(v) <= 40), "Use −40 to +40 °C.");

// The date and time picker gives "YYYY-MM-DDTHH:mm" in Cairo time; time is typed as 24-hour (P012).
const when = z
  .string()
  .refine(
    (v) => v === "" || /^\d{4}-\d{2}-\d{2}T([01]\d|2[0-3]):[0-5]\d$/u.test(v),
    "Pick a date and type a 24-hour time, like 14:05.",
  );

const place = (label: string) =>
  z
    .string()
    .trim()
    .refine((v) => v === "" || v.length >= 2, `${label}: at least 2 characters.`)
    .refine((v) => v.length <= 100, `${label}: 100 characters or fewer.`);

export const shipmentSchema = z
  .object({
    intent: z.enum(["draft", "planned"]),
    company_id: z.string(),
    truck_id: z.string(),
    driver_id: z.string(),
    origin: place("From"),
    destination: place("To"),
    temp_min_c: temp,
    temp_max_c: temp,
    planned_start: when,
    planned_end: when,
  })
  .superRefine((v, ctx) => {
    const need = (field: keyof typeof v, message: string) => {
      if (!v[field]) ctx.addIssue({ code: "custom", path: [field], message });
    };
    if (!v.company_id && (v.truck_id || v.driver_id)) {
      ctx.addIssue({
        code: "custom",
        path: ["company_id"],
        message: "Choose a company before a truck or driver.",
      });
    }
    if (v.intent === "planned") {
      need("company_id", "Choose a company.");
      need("truck_id", "Choose a truck.");
      need("driver_id", "Choose a driver.");
      need("origin", "From is required.");
      need("destination", "To is required.");
      need("temp_min_c", "Minimum temperature is required.");
      need("temp_max_c", "Maximum temperature is required.");
      need("planned_start", "Planned start is required.");
      need("planned_end", "Planned end is required.");
    }
    if (v.temp_min_c !== "" && v.temp_max_c !== "" && Number(v.temp_min_c) > Number(v.temp_max_c)) {
      ctx.addIssue({
        code: "custom",
        path: ["temp_max_c"],
        message: "The maximum can't be below the minimum.",
      });
    }
    if (v.planned_start && v.planned_end && v.planned_end <= v.planned_start) {
      ctx.addIssue({
        code: "custom",
        path: ["planned_end"],
        message: "The planned end must be after the planned start.",
      });
    }
  });
export type ShipmentForm = z.infer<typeof shipmentSchema>;

// P008 rule 12: a cancel reason is 2 to 200 characters.
export const cancelSchema = z.object({
  reason: z
    .string()
    .trim()
    .min(2, "Give a reason of at least 2 characters.")
    .max(200, "Use 200 characters or fewer."),
});
export type CancelForm = z.infer<typeof cancelSchema>;
