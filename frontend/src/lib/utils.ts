import { type ClassValue, clsx } from "clsx";
import { twMerge } from "tailwind-merge";

/** shadcn/ui's class helper: clsx joins, tailwind-merge drops clashing classes (tdrs/T006). */
export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}
