// tasks/T001 acceptance: check:tokens passes token classes and fails a raw #hex or px value.
import { describe, expect, it } from "vitest";

// @ts-expect-error: plain .mjs script without type declarations
import { findViolations } from "../../scripts/check-tokens.mjs";

describe("check:tokens", () => {
  it("passes token classes and the layout variable shorthand", () => {
    const ok = `<div className="bg-background text-muted-foreground p-6 w-(--layout-sidebar) data-[state=open]:bg-muted" />`;
    expect(findViolations(ok)).toEqual([]);
  });

  it.each([
    ["a raw #hex colour", `<div style={{ color: "#123456" }} />`],
    ["a raw px value", `<div style={{ width: "37px" }} />`],
    ["an arbitrary value class", `<div className="w-[37px]" />`],
    ["an rgb() colour", `const c = "rgb(0 0 0)";`],
  ])("fails %s", (_label, text) => {
    expect(findViolations(text).length).toBeGreaterThan(0);
  });
});
