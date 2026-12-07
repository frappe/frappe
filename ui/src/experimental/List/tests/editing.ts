// The editable List the editing tests mount, and the events they send it.
import { vi } from "vitest";
import { reactive } from "vue";
import { List } from "../index";
import type { CellChange, ListColumn, ListRowData } from "../types";
import { flush, mount } from "./mount";

export { flush };

// The list loads the field kit once it edits; loading it here keeps that out of each test's time.
await import("../../../components/Fields/fieldTypes");

export const columns: ListColumn[] = [
  { fieldname: "title", label: "Title", opensRow: true },
  {
    fieldname: "status",
    label: "Status",
    editable: true,
    field: { fieldname: "status", fieldtype: "Data" },
  },
  {
    fieldname: "hot",
    label: "Hot",
    editable: true,
    field: { fieldname: "hot", fieldtype: "Check" },
  },
  {
    fieldname: "owner",
    label: "Owner",
    field: { fieldname: "owner", fieldtype: "Data" },
  },
  {
    fieldname: "amount",
    label: "Amount",
    editable: true,
    field: { fieldname: "amount", fieldtype: "Int" },
  },
  {
    fieldname: "stage",
    label: "Stage",
    editable: true,
    field: {
      fieldname: "stage",
      fieldtype: "Select",
      options: "Lead\nWon\nLost",
    },
  },
  {
    fieldname: "score",
    label: "Score",
    editable: true,
    field: { fieldname: "score", fieldtype: "Rating" },
  },
];
export const rowLink = (row: ListRowData) => `/deal/${row.name}`;

export function freshRows() {
  return reactive([
    {
      name: "A",
      title: "Acme",
      status: "Open",
      hot: 0,
      owner: "x",
      amount: 5,
      stage: "Lead",
      score: 0,
    },
    {
      name: "B",
      title: "Globex",
      status: "Won",
      hot: 1,
      owner: "y",
      amount: 9,
      stage: "Won",
      score: 0.4,
    },
  ]);
}

export async function settle() {
  await new Promise((resolve) => setTimeout(resolve));
  await flush();
}

export async function mountEditable(props: Record<string, unknown> = {}) {
  const saveCell = vi.fn(({ row, column, value }: CellChange) => {
    row[column.fieldname] = value;
  });
  const mounted = await mount(List, {
    columns,
    rows: freshRows(),
    rowLink,
    saveCell,
    ...props,
  });
  await settle();
  return { ...mounted, saveCell };
}

export function cell(root: HTMLElement, id: string) {
  return root.querySelector<HTMLElement>(`[data-list-cell="${id}"]`)!;
}

export function press(
  target: Element,
  key: string,
  init: KeyboardEventInit = {}
) {
  target.dispatchEvent(
    new KeyboardEvent("keydown", {
      key,
      bubbles: true,
      cancelable: true,
      ...init,
    })
  );
}

export async function typeInto(root: HTMLElement, id: string, text: string) {
  const input = cell(root, id).querySelector("input")!;
  input.value = text;
  input.dispatchEvent(new Event("input", { bubbles: true }));
  await flush();
  return input;
}
