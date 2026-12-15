import { describe, expect, it, vi } from "vitest";

vi.mock("frappe-ui", () => ({ call: vi.fn() }));

import { doctypeSearch } from "../capabilities";

describe("doctype search", () => {
  it("keeps the doctype's own search when the host gives no query", () => {
    expect(doctypeSearch("", "read", { istable: 0 })).toEqual({
      query: "",
      filters: { istable: 0 },
    });
  });

  it("searches with the host's query, filtered by permission type", () => {
    expect(doctypeSearch("app.api.doctypes", "create", { istable: 0 })).toEqual({
      query: "app.api.doctypes",
      filters: { istable: 0, ptype: "create" },
    });
  });
});
