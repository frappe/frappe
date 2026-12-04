import { describe, expect, it } from "vitest";
import { gridColumnWidth } from "../gridColumnWidth";

describe("gridColumnWidth", () => {
  it("maps `columns` to desk v1's pixel widths", () => {
    const widths = Array.from({ length: 10 }, (_, i) =>
      gridColumnWidth({ fieldtype: "Data", gridColumns: i + 1 })
    );
    expect(widths).toEqual([60, 100, 140, 200, 250, 300, 350, 400, 450, 500]);
  });

  it("gives an Auto column its fieldtype's default", () => {
    expect(gridColumnWidth({ fieldtype: "Check" })).toBe(60);
    expect(gridColumnWidth({ fieldtype: "Currency" })).toBe(100);
    expect(gridColumnWidth({ fieldtype: "Small Text" })).toBe(200);
    expect(gridColumnWidth({ fieldtype: "Link" })).toBe(140);
  });

  it("lets `columns` win over the fieldtype", () => {
    expect(gridColumnWidth({ fieldtype: "Check", gridColumns: 4 })).toBe(200);
  });

  it("reads a width off v1's map as Auto", () => {
    expect(gridColumnWidth({ fieldtype: "Int", gridColumns: 13 })).toBe(100);
  });
});
