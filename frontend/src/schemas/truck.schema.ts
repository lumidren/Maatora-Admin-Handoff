// Trucks (tasks/T005, P005): plate required; model 1–100 and note up to 500 when given.
import { z } from "zod";

import { isValidPlate, PLATE_MESSAGE } from "./plate";

export const truckSchema = z.object({
  plate: z.string().refine(isValidPlate, PLATE_MESSAGE),
  model: z.string().trim().max(100, "Model: use 100 characters or fewer."),
  note: z.string().trim().max(500, "Note: use 500 characters or fewer."),
});
export type TruckForm = z.infer<typeof truckSchema>;
