import { describe, expect, it } from "vitest";

// The same files pytest runs (backend/tests/test_trucks.py, test_stock.py), so rules never drift (tdrs/T007).
import fixtures from "../../../shared/fixtures/plates.json";
import purchaseFixtures from "../../../shared/fixtures/purchases.json";
import { signInSchema } from "./auth.schema";
import { companySchema, contractEditSchema, contractSchema } from "./company.schema";
import { purchaseSchema } from "./device.schema";
import { driverSchema } from "./driver.schema";
import { formatPlate, isValidPlate, normalizePlate } from "./plate";
import { shipmentSchema } from "./shipment.schema";
import { truckSchema } from "./truck.schema";

describe("plates (P005 rule 1, shared/fixtures/plates.json)", () => {
  it.each(fixtures.valid)("accepts $note", ({ input, expected }) => {
    expect(normalizePlate(input)).toBe(expected);
    expect(isValidPlate(input)).toBe(true);
  });

  it.each(fixtures.invalid)("refuses $note", ({ input }) => {
    expect(isValidPlate(input)).toBe(false);
  });

  it("makes differently typed copies of one plate equal", () => {
    expect(normalizePlate("أ ب ٣٤٥")).toBe(normalizePlate("اب345"));
  });

  it("shows each letter apart, then the digits, as on the truck (P005 rule 8)", () => {
    const nbsp = "\u00A0";
    expect(formatPlate("ابج1234")).toBe(`ا${nbsp}ب${nbsp}ج${nbsp}1234`);
    expect(formatPlate("ط345")).toBe(`ط${nbsp}345`);
    // A spaced plate goes back to the stored form, so edits and search still match.
    expect(normalizePlate(formatPlate("ابج1234"))).toBe("ابج1234");
    // Anything that isn't a plate is shown unchanged.
    expect(formatPlate("ABC")).toBe("ABC");
  });

  it("limits model and note", () => {
    const ok = { plate: "ط345", model: "", note: "" };
    expect(truckSchema.safeParse(ok).success).toBe(true);
    expect(truckSchema.safeParse({ ...ok, model: "x".repeat(101) }).success).toBe(false);
    expect(truckSchema.safeParse({ ...ok, note: "x".repeat(501) }).success).toBe(false);
  });
});

describe("drivers (P006)", () => {
  it("needs a 2 to 60 character name", () => {
    expect(driverSchema.safeParse({ full_name: "A", phone: "01001234567" }).success).toBe(false);
    expect(
      driverSchema.safeParse({ full_name: "x".repeat(61), phone: "01001234567" }).success,
    ).toBe(false);
    expect(
      driverSchema.safeParse({ full_name: "Ahmed Samir", phone: "0100 123 4567" }).success,
    ).toBe(true);
  });

  it("only lightly checks the phone; the backend decides the rest", () => {
    const name = "Ahmed Samir";
    expect(driverSchema.safeParse({ full_name: name, phone: "+966 50 123 4567" }).success).toBe(
      true,
    );
    expect(driverSchema.safeParse({ full_name: name, phone: "" }).success).toBe(false);
    expect(driverSchema.safeParse({ full_name: name, phone: "0100" }).success).toBe(false);
    expect(driverSchema.safeParse({ full_name: name, phone: "0100abc4567" }).success).toBe(false);
  });
});

describe("companies and contracts (P003, P004)", () => {
  const company = {
    name: "Nile Fresh",
    contract_signed_on: "2026-12-01",
    contract_starts_on: "2026-12-05",
    contact_name: "Mona Adel",
    contact_phone: "0100 123 4567",
    contact_email: "mona@nilefresh.example",
    contact_address: "12 Tahrir St, Cairo",
  };

  it("needs all four contact fields and both dates", () => {
    expect(companySchema.safeParse(company).success).toBe(true);
    expect(companySchema.safeParse({ ...company, contact_email: "" }).success).toBe(false);
    expect(companySchema.safeParse({ ...company, contract_starts_on: "" }).success).toBe(false);
    expect(companySchema.safeParse({ ...company, name: "x".repeat(101) }).success).toBe(false);
  });

  const pdf = new File(["%PDF-1.4"], "contract.pdf", { type: "application/pdf" });
  const contract = {
    number: "C-1",
    contractor_name: "Mona Adel",
    signed_on: "2026-12-01",
    starts_on: "2026-12-05",
    ends_on: "",
  };

  it("needs the PDF when adding, not when editing", () => {
    expect(contractSchema.safeParse({ ...contract, file: pdf }).success).toBe(true);
    expect(contractSchema.safeParse({ ...contract, file: undefined }).success).toBe(false);
    expect(contractEditSchema.safeParse({ ...contract, file: undefined }).success).toBe(true);
  });

  it("refuses an end date before the start date", () => {
    expect(
      contractSchema.safeParse({ ...contract, ends_on: "2026-12-04", file: pdf }).success,
    ).toBe(false);
  });
});

describe("sign in (tasks/T003)", () => {
  it("never checks password length, so every attempt reaches the API", () => {
    expect(signInSchema.safeParse({ email: "a@b.co", password: "x" }).success).toBe(true);
    expect(signInSchema.safeParse({ email: "", password: "x" }).success).toBe(false);
  });
});

const planned = {
  intent: "planned" as const,
  company_id: "1",
  truck_id: "2",
  driver_id: "3",
  origin: "Obour City",
  destination: "Hurghada",
  temp_min_c: "2",
  temp_max_c: "8",
  planned_start: "2026-12-20T08:00",
  planned_end: "2026-12-20T18:00",
};

describe("shipments (P008 rules 2, 3 and 12)", () => {
  it("saves a draft with no company, truck or driver", () => {
    const draft = {
      ...planned,
      intent: "draft" as const,
      company_id: "",
      truck_id: "",
      driver_id: "",
      origin: "",
      destination: "",
      temp_min_c: "",
      temp_max_c: "",
      planned_start: "",
      planned_end: "",
    };
    expect(shipmentSchema.safeParse(draft).success).toBe(true);
  });

  it("refuses a planned shipment with fields missing", () => {
    expect(shipmentSchema.safeParse({ ...planned, truck_id: "" }).success).toBe(false);
  });

  it.each([
    ["−41 °C", { temp_min_c: "-41" }],
    ["2.55 °C", { temp_min_c: "2.55" }],
    ["minimum above maximum", { temp_min_c: "9", temp_max_c: "8" }],
    ["end before start", { planned_end: "2026-12-20T07:00" }],
    ["a one-letter origin", { origin: "A" }],
  ])("refuses %s", (_label, change) => {
    expect(shipmentSchema.safeParse({ ...planned, ...change }).success).toBe(false);
  });

  it("accepts a complete planned shipment", () => {
    expect(shipmentSchema.safeParse(planned).success).toBe(true);
  });
});

describe("purchases (P009, shared/fixtures/purchases.json)", () => {
  it.each(purchaseFixtures.valid)("accepts $note", ({ input }) => {
    expect(purchaseSchema.safeParse({ ...input, receipt: undefined }).success).toBe(true);
  });

  it.each(purchaseFixtures.invalid)("refuses $note", ({ input }) => {
    expect(purchaseSchema.safeParse({ ...input, receipt: undefined }).success).toBe(false);
  });
});
