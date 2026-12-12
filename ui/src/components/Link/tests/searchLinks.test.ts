// The Link search seam on develop: it posts to `frappe.desk.search.search_link` and reads the
// `message` rows that endpoint answers with. Fetch is faked at the wire.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { searchLinks } from "../searchLinks";
import { readLinkTitle } from "../readLinkTitle";
import { useLinkSearch } from "../../../composables/useLinkSearch";

const rows = [
  { value: "admin@example.com", label: "Administrator", description: "admin@example.com, Admin" },
  { value: "jane@example.com", description: "Jane" },
];
let fetched: { url: string; init: RequestInit }[];

beforeEach(() => {
  fetched = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      fetched.push({ url, init });
      return new Response(JSON.stringify({ message: rows }), { status: 200 });
    })
  );
});

afterEach(() => vi.unstubAllGlobals());

describe("searchLinks", () => {
  it("posts the doctype, text and filters to search_link and returns its rows", async () => {
    const found = await searchLinks("User", { txt: "ad", filters: { enabled: 1 } });
    expect(found).toEqual(rows);
    expect(fetched).toHaveLength(1);
    expect(fetched[0].url).toBe("/api/method/frappe.desk.search.search_link");
    expect(fetched[0].init.method).toBe("POST");
    expect(JSON.parse(fetched[0].init.body as string)).toEqual({
      doctype: "User",
      txt: "ad",
      filters: { enabled: 1 },
    });
  });

  it("sends a limit as search_link's page_length", async () => {
    await searchLinks("User", { txt: "", limit: 5 });
    expect(JSON.parse(fetched[0].init.body as string).page_length).toBe(5);
  });

  it("sends a query to search_link when set", async () => {
    await searchLinks("DocType", { txt: "", query: "app.api.doctypes" });
    expect(JSON.parse(fetched[0].init.body as string).query).toBe("app.api.doctypes");
  });
});

describe("a Link search on develop", () => {
  it("returns search_link's rows as picker options", async () => {
    const search = useLinkSearch("User");
    await search.search("");
    expect(search.data.value).toEqual([
      { value: "admin@example.com", label: "Administrator", description: "Admin" },
      { value: "jane@example.com", label: "jane@example.com", description: "Jane" },
    ]);
  });
});

describe("readLinkTitle", () => {
  it("posts the doctype and name to get_link_title and returns its answer", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit) => {
        fetched.push({ url, init });
        return new Response(JSON.stringify({ message: "Acme Corp" }), { status: 200 });
      })
    );
    expect(await readLinkTitle("Customer", "CUST-1")).toBe("Acme Corp");
    expect(fetched[0].url).toBe("/api/method/frappe.desk.search.get_link_title");
    expect(JSON.parse(fetched[0].init.body as string)).toEqual({
      doctype: "Customer",
      docname: "CUST-1",
    });
  });
});
