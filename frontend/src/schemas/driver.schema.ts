// Drivers (tasks/T011, P006): a 2 to 60 character name and a phone the backend converts to E.164.
import { z } from "zod";

import { phone } from "./common";

export const driverSchema = z.object({
  full_name: z
    .string()
    .trim()
    .min(2, "Enter at least 2 characters.")
    .max(60, "Use 60 characters or fewer."),
  phone: phone("Phone"),
});
export type DriverForm = z.infer<typeof driverSchema>;
