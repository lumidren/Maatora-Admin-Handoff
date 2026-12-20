// components.md "Date and time picker" · P012 rule 6: a keyboard-navigable calendar grid that
// shows "10 Dec 2026", and values kept as "YYYY-MM-DD" / "YYYY-MM-DDTHH:mm" strings.
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { DatePicker, joinDateTime, splitDateTime, tidyTime } from "@/components/DatePicker";
import { addDays, addMonths, Calendar, longDate, parseDateKey } from "@/components/ui/calendar";
import { shipmentSchema } from "@/schemas/shipment.schema";

const focusedDay = () => document.activeElement?.getAttribute("data-day");

describe("calendar date maths", () => {
  it("moves days and months without time zone drift", () => {
    expect(addDays("2026-12-31", 1)).toBe("2027-01-01");
    expect(addDays("2026-03-01", -1)).toBe("2026-02-28");
    expect(addMonths("2026-01-31", 1)).toBe("2026-02-28");
    expect(addMonths("2026-12-10", -12)).toBe("2025-12-10");
  });

  it("refuses dates that don't exist", () => {
    expect(parseDateKey("2026-02-30")).toBeNull();
    expect(parseDateKey("10/12/2026")).toBeNull();
  });

  it("names each day in full for screen readers", () => {
    expect(longDate("2026-12-10")).toBe("10 December 2026");
  });
});

describe("calendar keyboard (WAI-ARIA date picker grid)", () => {
  function renderCalendar(onSelect = vi.fn(), extra: { min?: string; max?: string } = {}) {
    render(
      <Calendar value="2026-12-10" today="2026-12-21" onSelect={onSelect} autoFocus {...extra} />,
    );
    return onSelect;
  }

  it("starts on the picked day, with weeks starting on Saturday", () => {
    renderCalendar();
    expect(focusedDay()).toBe("2026-12-10");
    const headers = screen.getAllByRole("columnheader").map((h) => h.textContent);
    expect(headers[0]).toBe("Sa");
    expect(screen.getByRole("grid", { name: "December 2026" })).toBeInTheDocument();
  });

  it("moves with arrows, Home/End and PageUp/PageDown, and picks with Enter", () => {
    const onSelect = renderCalendar();
    const grid = screen.getByRole("grid");
    fireEvent.keyDown(grid, { key: "ArrowRight" });
    expect(focusedDay()).toBe("2026-12-11");
    fireEvent.keyDown(grid, { key: "ArrowDown" });
    expect(focusedDay()).toBe("2026-12-18");
    // 18 Dec 2026 is a Friday: Home goes back to Saturday 12 Dec, End forward to Friday.
    fireEvent.keyDown(grid, { key: "Home" });
    expect(focusedDay()).toBe("2026-12-12");
    fireEvent.keyDown(grid, { key: "End" });
    expect(focusedDay()).toBe("2026-12-18");
    fireEvent.keyDown(grid, { key: "PageDown" });
    expect(focusedDay()).toBe("2027-01-18");
    expect(screen.getByRole("grid", { name: "January 2027" })).toBeInTheDocument();
    fireEvent.keyDown(grid, { key: "PageUp", shiftKey: true });
    expect(focusedDay()).toBe("2026-01-18");
    fireEvent.click(screen.getByRole("button", { name: "18 January 2026" }));
    expect(onSelect).toHaveBeenCalledWith("2026-01-18");
  });

  it("won't pick a day after max", () => {
    const onSelect = renderCalendar(vi.fn(), { max: "2026-12-21" });
    const late = screen.getByRole("button", { name: "22 December 2026" });
    expect(late).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(late);
    expect(onSelect).not.toHaveBeenCalled();
  });

  it("marks today", () => {
    renderCalendar();
    expect(screen.getByRole("button", { name: "21 December 2026" })).toHaveAttribute(
      "aria-current",
      "date",
    );
  });
});

describe("date picker", () => {
  it('shows the picked date like "10 Dec 2026" and clears an optional one', () => {
    const onChange = vi.fn();
    render(<DatePicker id="d" value="2026-12-10" onChange={onChange} clearable />);
    expect(screen.getByText("10 Dec 2026")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clear date" }));
    expect(onChange).toHaveBeenCalledWith("");
  });

  it("shows the placeholder when empty", () => {
    render(<DatePicker id="d" value="" onChange={vi.fn()} />);
    expect(screen.getByText("Pick a date")).toBeInTheDocument();
  });
});

describe("date and time value", () => {
  it("tidies typed 24-hour times", () => {
    expect(tidyTime("9:05")).toBe("09:05");
    expect(tidyTime("1405")).toBe("14:05");
    expect(tidyTime("25:00")).toBe("25:00");
  });

  it("keeps the datetime-local shape", () => {
    expect(joinDateTime("2026-12-10", "14:05")).toBe("2026-12-10T14:05");
    expect(joinDateTime("", "")).toBe("");
    expect(splitDateTime("2026-12-10T14:05")).toEqual({ date: "2026-12-10", time: "14:05" });
  });

  it("refuses a time that isn't 24-hour", () => {
    const base = {
      intent: "draft" as const,
      company_id: "",
      truck_id: "",
      driver_id: "",
      origin: "",
      destination: "",
      temp_min_c: "",
      temp_max_c: "",
      planned_end: "",
    };
    expect(shipmentSchema.safeParse({ ...base, planned_start: "2026-12-10T14:05" }).success).toBe(
      true,
    );
    expect(shipmentSchema.safeParse({ ...base, planned_start: "2026-12-10T2:5" }).success).toBe(
      false,
    );
    expect(shipmentSchema.safeParse({ ...base, planned_start: "2026-12-10T" }).success).toBe(false);
  });
});
