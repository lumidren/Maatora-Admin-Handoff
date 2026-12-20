// Egyptian plate rules (P005 rule 1, tdrs/T007, tasks/T005 step 3), the same as
// backend/app/schemas/plate.py. Both run shared/fixtures/plates.json so they never drift.
// normalizePlate never throws (used by search); isValidPlate rejects bad plates (used on save).
const ARABIC_INDIC = "٠١٢٣٤٥٦٧٨٩";
const LETTER_VARIANTS: Record<string, string> = { أ: "ا", إ: "ا", آ: "ا", ي: "ى", ة: "ه" };
// Unicode Bidi controls U+202A–U+202E and U+2066–U+2069 (tdrs/T007).
const BIDI_CONTROLS = /[\u202A-\u202E\u2066-\u2069]/gu;

// An explicit allowlist of Arabic letters, never a broad U+0600 range (no tashkeel or tatweel).
export const PLATE_RE = /^[ابتثجحخدذرزسشصضطظعغفقكلمنهوى]{1,3}[0-9]{1,4}$/u;

export function normalizePlate(input: string): string {
  let out = "";
  for (const ch of input.replace(BIDI_CONTROLS, "").replace(/\s+/gu, "")) {
    const digit = ARABIC_INDIC.indexOf(ch);
    if (digit >= 0) out += String(digit);
    else out += LETTER_VARIANTS[ch] ?? ch;
  }
  return out;
}

export function isValidPlate(input: string): boolean {
  return PLATE_RE.test(normalizePlate(input));
}

/**
 * P005 rule 8: show a plate as it is printed on the truck, each letter on its own
 * with a small space after it, then the digits ("ابج1234" becomes "ا ب ج 1234").
 * Display only: plates are still saved and searched without spaces.
 * The spaces are no-break spaces, so a plate never wraps across two lines.
 */
export function formatPlate(plate: string): string {
  const parts = splitPlate(plate);
  return parts ? `${parts.letters}\u00A0${parts.digits}` : plate;
}

/** The plate's letters, each set apart, and its digits; null when it isn't a plate. */
export function splitPlate(plate: string): { letters: string; digits: string } | null {
  const [, letters, digits] = /^(\D+)(\d+)$/u.exec(normalizePlate(plate)) ?? [];
  return letters && digits ? { letters: [...letters].join("\u00A0"), digits } : null;
}

export const PLATE_MESSAGE =
  "Enter 1 to 3 Arabic letters followed by 1 to 4 digits, for example ط 345.";
