import { describe, expect, it } from "vitest";
import {
  encodeClause,
  formatBytes,
  formatDate,
  formatDateTime,
  formatMoney,
  formatPct,
  groupIndian,
  humanize,
  moneyParts,
} from "./format";

describe("groupIndian", () => {
  it.each([
    ["0", "0"],
    ["123", "123"],
    ["1234", "1,234"],
    ["12345", "12,345"],
    ["123456", "1,23,456"],
    ["1234567", "12,34,567"],
    ["13620000", "1,36,20,000"],
    ["0001234", "1,234"],
  ])("%s -> %s", (input, out) => expect(groupIndian(input)).toBe(out));
});

describe("formatMoney", () => {
  it("formats decimal strings with Indian grouping", () => {
    expect(formatMoney("1234567.89")).toBe("12,34,567.89");
    expect(formatMoney("13620.00", { symbol: true })).toBe("₹13,620.00");
  });
  it("never rounds and pads to two places", () => {
    expect(formatMoney("10.5")).toBe("10.50");
    expect(formatMoney("10")).toBe("10.00");
    expect(formatMoney("0.129")).toBe("0.129");
  });
  it("keeps values beyond 2^53 exact", () => {
    expect(formatMoney("98765432109876543210.99")).toBe("9,87,65,43,21,09,87,65,43,210.99");
  });
  it("treats -0.00 as zero", () => {
    expect(formatMoney("-0.00")).toBe("0.00");
    expect(formatMoney("-0.00", { zero: "–" })).toBe("–");
    expect(moneyParts("-0.00")?.negative).toBe(false);
  });
  it("shows negatives with a minus or parentheses", () => {
    expect(formatMoney("-1234.00")).toBe("-1,234.00");
    expect(formatMoney("-1234.00", { parens: true })).toBe("(1,234.00)");
  });
  it("handles empty and non-numeric input", () => {
    expect(formatMoney(null)).toBe("–");
    expect(formatMoney(undefined)).toBe("–");
    expect(formatMoney("")).toBe("–");
    expect(formatMoney("abc")).toBe("abc");
    expect(formatMoney("1,000.00")).toBe("1,000.00");
  });
  it("shows zero as a dash when asked", () => {
    expect(formatMoney("0.00", { zero: "–" })).toBe("–");
    expect(formatMoney("0.00")).toBe("0.00");
  });
});

describe("other formatters", () => {
  it("percent trims trailing zeros", () => {
    expect(formatPct("12.5000")).toBe("12.5%");
    expect(formatPct("10")).toBe("10%");
    expect(formatPct("10.00")).toBe("10%");
    expect(formatPct(null)).toBe("–");
  });
  it("dates", () => {
    expect(formatDate("2025-06-12")).toBe("12 Jun 2025");
    expect(formatDate(null)).toBe("–");
    expect(formatDateTime("2025-06-12T14:05:00")).toBe("12 Jun 2025, 14:05");
  });
  it("humanize", () => {
    expect(humanize("pass_with_warnings")).toBe("Pass with warnings");
    expect(humanize("SNAPSHOT_CHANGED")).toBe("Snapshot changed");
  });
  it("bytes", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(620032)).toBe("606 KB");
  });
  it("clause encoding", () => {
    expect(encodeClause("21(d)")).toBe("21%28d%29");
  });
});
