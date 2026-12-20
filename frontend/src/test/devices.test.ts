// tasks/T006, T007, T008: device form rules, the safe Device stock link and log labels.
import { describe, expect, it } from "vitest";

import { stockLink } from "@/components/AlertsTab";
import { actionLabel } from "@/pages/ActivityLogPage";
import { installSchema, purchaseSchema } from "@/schemas/device.schema";

const purchase = {
  purchased_on: "2026-12-01",
  model: "FMC130",
  quantity: "2",
  bought_by: "Omar",
  received_by: "Mustafa",
  supplier: "",
  total_cost: "",
};

describe("purchase form", () => {
  it("accepts a purchase with no cost, and a cost with commas", () => {
    expect(purchaseSchema.safeParse(purchase).success).toBe(true);
    const r = purchaseSchema.safeParse({ ...purchase, total_cost: "1,250.50" });
    expect(r.success && r.data.total_cost).toBe("1250.50");
  });

  it("refuses a future date, quantity 0 and a cost with 3 decimals", () => {
    expect(purchaseSchema.safeParse({ ...purchase, purchased_on: "2999-01-01" }).success).toBe(
      false,
    );
    expect(purchaseSchema.safeParse({ ...purchase, quantity: "0" }).success).toBe(false);
    expect(purchaseSchema.safeParse({ ...purchase, total_cost: "12.345" }).success).toBe(false);
    expect(purchaseSchema.safeParse({ ...purchase, total_cost: "-5" }).success).toBe(false);
  });
});

describe("install form", () => {
  it("needs a device, a truck and the installer's phone", () => {
    const r = installSchema.safeParse({
      device_id: "",
      truck_id: "",
      installer_name: "Hany",
      installer_phone: "+20",
      installed_on: "2026-12-01",
    });
    expect(r.success).toBe(false);
    const fields = r.success ? [] : r.error.issues.map((i) => i.path[0]);
    expect(fields).toEqual(expect.arrayContaining(["device_id", "truck_id", "installer_phone"]));
  });
});

describe("alert link to Device stock (P014 rule 2)", () => {
  it("encodes the Device ID so it can't add parameters", () => {
    expect(stockLink({ device_code: "MT-0043", status: "open" })).toBe("/stock?search=MT-0043");
    const link = stockLink({ device_code: "A&tab=x#y", status: "resolved" });
    const qs = new URLSearchParams(link.split("?")[1]);
    expect(qs.get("search")).toBe("A&tab=x#y");
    expect(qs.get("show_archived")).toBe("true");
    expect(qs.get("tab")).toBeNull();
  });
});

describe("activity log labels", () => {
  it("reads like words", () => {
    expect(actionLabel("device.fault_reported")).toBe("Device fault reported");
    expect(actionLabel("auth.sign_in_failed")).toBe("Auth sign in failed");
  });
});
