// Assigned To (`_assign`) holds user IDs as a JSON list: its value input picks a user, and the
// wire condition stays a `LIKE %<user>%` member match.
import { describe, expect, it } from "vitest";
import { getFilterableFields } from "../getFilterableFields";
import { conditionFor, getOperators } from "../operators";
import { parseFilters, serializeFilters } from "../filters";
import { placeholder, valueControl } from "../valueControl";
import type { FilterField, FilterOperator } from "../types";

const ASSIGNED_TO = getFilterableFields([], "ToDo").find((f) => f.fieldname === "_assign")!;
const ME = [{ label: "@me", value: "@me" }];

const condition = (operator: FilterOperator, value = "") => ({
  fieldname: "_assign",
  operator,
  value,
  field: ASSIGNED_TO,
});

describe("Assigned To field", () => {
  it("is a Text column whose values are users", () => {
    expect(ASSIGNED_TO).toMatchObject({ fieldtype: "Text", options: "User" });
  });

  it("keeps the member operators and starts on like", () => {
    expect(getOperators(ASSIGNED_TO.fieldtype, "_assign").map((o) => o.value)).toEqual([
      "like",
      "not like",
      "is",
    ]);
    expect(conditionFor(ASSIGNED_TO)).toMatchObject({ operator: "like", value: "" });
  });
});

describe("Assigned To value input", () => {
  it("picks a user for like and not like", () => {
    for (const operator of ["like", "not like"] as const) {
      const spec = valueControl(condition(operator));
      expect(spec.control).toBe("link");
      expect(spec.props.field).toMatchObject({
        fieldname: "_assign",
        fieldtype: "Link",
        options: "User",
        placeholder: "Select a Value",
      });
    }
  });

  it("offers @me only when the host resolves it", () => {
    expect(valueControl(condition("like"), { currentUserOption: true }).props.extraOptions).toEqual(
      ME
    );
    expect(valueControl(condition("like")).props.extraOptions).toEqual([]);
  });

  it("picks users when a host declares the field without options", () => {
    const declared: FilterField = { ...ASSIGNED_TO, options: undefined };
    const spec = valueControl(
      { fieldname: "_assign", operator: "like", value: "", field: declared },
      { currentUserOption: true }
    );
    expect(spec.props.field).toMatchObject({ fieldtype: "Link", options: "User" });
    expect(spec.props.extraOptions).toEqual(ME);
  });

  it("stays Set / Not Set for is", () => {
    expect(valueControl(condition("is", "set")).control).toBe("set");
  });

  it("prompts for a pick, not for text", () => {
    expect(placeholder(condition("like"))).toBe("Select a Value");
  });

  it("leaves a text field's like on text", () => {
    const title: FilterField = { label: "Title", value: "title", fieldname: "title", fieldtype: "Data" };
    const spec = valueControl({ fieldname: "title", operator: "like", value: "", field: title });
    expect(spec.control).toBe("text");
  });
});

describe("Assigned To on the wire", () => {
  it("wraps the picked user ID in %", () => {
    expect(serializeFilters([condition("like", "a1b2c3d4e5")])).toEqual([
      ["_assign", "LIKE", "%a1b2c3d4e5%"],
    ]);
    expect(serializeFilters([condition("not like", "@me")])).toEqual([
      ["_assign", "NOT LIKE", "%@me%"],
    ]);
  });

  it("reads a stored %<user>% back as the bare user ID", () => {
    const [parsed] = parseFilters([ASSIGNED_TO], [["_assign", "LIKE", "%a1b2c3d4e5%"]]);
    expect(parsed).toMatchObject({ operator: "like", value: "a1b2c3d4e5" });
    expect(serializeFilters([parsed])).toEqual([["_assign", "LIKE", "%a1b2c3d4e5%"]]);
  });

  it("loads an old free-text value as it was typed, and matches the same records", () => {
    const [parsed] = parseFilters([ASSIGNED_TO], [["_assign", "NOT LIKE", "%john%"]]);
    expect(parsed).toMatchObject({ operator: "not like", value: "john" });
    expect(serializeFilters([parsed])).toEqual([["_assign", "NOT LIKE", "%john%"]]);
  });

  it("keeps a value with wildcards inside as stored", () => {
    const wire: [string, string, string] = ["_assign", "LIKE", "%jo%hn%"];
    const [parsed] = parseFilters([ASSIGNED_TO], [wire]);
    expect(parsed.value).toBe("%jo%hn%");
    expect(serializeFilters([parsed])).toEqual([wire]);
  });

  it("keeps is set as it is", () => {
    expect(parseFilters([ASSIGNED_TO], [["_assign", "is", "set"]])[0].value).toBe("set");
  });
});
