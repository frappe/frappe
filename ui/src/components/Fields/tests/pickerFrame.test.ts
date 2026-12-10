import { describe, expect, it } from "vitest";
import { usePickerFrame } from "../inputFrame";
import type { FieldComponentProps } from "../types";

const props = (panel: boolean): FieldComponentProps => ({
  field: { fieldname: "f", fieldtype: "Select", label: "F" },
  modelValue: null,
  panel,
});

describe("a picker's frame in a panel row", () => {
  it("opens its list below the row by default", () => {
    expect(usePickerFrame(props(true)).value).toMatchObject({
      side: "bottom",
      align: "start",
    });
  });

  it("opens its list over the row with `overRow`: no side or align, so frappe-ui aligns it on the item", () => {
    const frame = usePickerFrame(props(true), { overRow: true }).value;
    expect(frame).toEqual({ variant: "ghost", size: "sm", class: "w-full" });
  });

  it("keeps its label outside a panel", () => {
    expect(usePickerFrame(props(false), { overRow: true }).value).toMatchObject(
      { label: "F" },
    );
  });
});
