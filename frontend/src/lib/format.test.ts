// P012 rule 6 formats.
import { describe, expect, it } from "vitest";

import {
  formatDate,
  formatMoney,
  formatTemp,
  formatTime,
  fromCairoInput,
  toCairoInput,
} from "./format";

describe("formats (P012)", () => {
  it("writes dates like 10 Dec 2026", () => {
    expect(formatDate("2026-12-10")).toBe("10 Dec 2026");
    expect(formatDate("2026-09-14")).toBe("14 Sep 2026");
  });

  it("writes 24-hour Cairo time", () => {
    expect(formatTime("2026-12-10T12:05:00Z")).toBe("14:05");
  });

  it("writes temperatures and money", () => {
    expect(formatTemp(5.5)).toBe("5.5 °C");
    expect(formatTemp(-18)).toBe("-18 °C");
    expect(formatMoney("1250.00")).toBe("EGP 1,250.00");
  });

  it("round-trips a Cairo date-time input", () => {
    const iso = fromCairoInput("2026-12-20T08:00");
    expect(iso).toBe("2026-12-20T06:00:00.000Z");
    expect(toCairoInput(iso)).toBe("2026-12-20T08:00");
  });
});
