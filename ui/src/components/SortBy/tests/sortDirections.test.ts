import { describe, expect, it } from "vitest";
import {
  getDefaultDirection,
  getDirectionOptions,
  getSortKind,
} from "../sortDirections";

const words = (fieldname: string, fieldtype?: string) =>
  getDirectionOptions(getSortKind(fieldname, fieldtype)).map((o) => o.label);

describe("sort direction words", () => {
  it("say Newest / Oldest for dates, times and the standard date fields", () => {
    for (const fieldtype of ["Date", "Datetime", "Time"]) {
      expect(words("closed_on", fieldtype)).toEqual([
        "Newest first",
        "Oldest first",
      ]);
    }
    expect(words("creation")).toEqual(["Newest first", "Oldest first"]);
    expect(words("modified")).toEqual(["Newest first", "Oldest first"]);
  });

  it("say Highest / Lowest for numbers", () => {
    for (const fieldtype of [
      "Int",
      "Float",
      "Currency",
      "Percent",
      "Rating",
      "Duration",
    ]) {
      expect(words("amount", fieldtype)).toEqual([
        "Highest first",
        "Lowest first",
      ]);
    }
  });

  it("say A → Z / Z → A for everything else", () => {
    expect(words("status", "Select")).toEqual(["A → Z", "Z → A"]);
    expect(words("name")).toEqual(["A → Z", "Z → A"]);
    expect(words("owner", "Link")).toEqual(["A → Z", "Z → A"]);
  });

  it("map each word to its direction", () => {
    expect(getDirectionOptions("date")).toEqual([
      { label: "Newest first", value: "desc" },
      { label: "Oldest first", value: "asc" },
    ]);
    expect(getDirectionOptions("text")).toEqual([
      { label: "A → Z", value: "asc" },
      { label: "Z → A", value: "desc" },
    ]);
  });

  it("start dates and numbers descending, text ascending", () => {
    expect(getDefaultDirection("date")).toBe("desc");
    expect(getDefaultDirection("number")).toBe("desc");
    expect(getDefaultDirection("text")).toBe("asc");
  });
});
