import { describe, expect, it, vi } from "vitest";
import {
  applyFirstPage,
  createHistoryPagination,
  createPagedSources,
  isPagedRow,
} from "../pagination";

const { submit } = vi.hoisted(() => ({ submit: vi.fn() }));

vi.mock("frappe-ui", () => ({
  createResource: () => ({ loading: false, submit }),
}));

const email = (key: string, extra = {}) => ({
  type: "email",
  key,
  data: {},
  ...extra,
});
const fromLead = { from_record: { doctype: "CRM Lead", name: "LEAD-1" } };

describe("history pagination", () => {
  const paginate = (sources = createPagedSources(), rows: unknown[] = []) =>
    createHistoryPagination("ToDo", "1", { data: rows } as never, sources);

  it("offers no older page before the first page answers", () => {
    expect(paginate().hasNextPage).toBe(false);
  });

  it("offers older emails once the first page says there are some", () => {
    const sources = createPagedSources();
    const pagination = paginate(sources);
    applyFirstPage(sources, { has_more_emails: true });
    expect(pagination.hasNextPage).toBe(true);
  });

  it("asks for older emails after the record's own, not another record's", () => {
    const sources = createPagedSources();
    const rows = [email("e1"), email("e2"), email("lead-e1", fromLead)];
    const pagination = paginate(sources, rows);
    applyFirstPage(sources, { has_more_emails: true });
    submit.mockClear();
    pagination.fetchNextPage();
    expect(submit).toHaveBeenCalledWith({ doctype: "ToDo", name: "1", start: 2 });
  });
});

describe("isPagedRow", () => {
  it("pages emails and milestones", () => {
    expect(isPagedRow(email("e1") as never)).toBe(true);
    expect(
      isPagedRow({ type: "log", key: "m1", data: { subtype: "milestone" } } as never)
    ).toBe(true);
  });

  it("leaves out a row another record lends", () => {
    expect(isPagedRow(email("lead-e1", fromLead) as never)).toBe(false);
  });
});
