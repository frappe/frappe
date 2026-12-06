// A grouped Link's sections: one search per group, each record in the first section that found it.
import { describe, expect, it } from "vitest";
import { linkSections, sectionOptions } from "../linkSections";

const option = (value: string) => ({ label: value, value });
const rows = (prefix: string, count: number) =>
  Array.from({ length: count }, (_, index) => option(`${prefix}${index + 1}`));

describe("linkSections", () => {
  it("merges the field's filters into each group's, in the groups' order", () => {
    const sections = linkSections({ status: "Open" }, [
      { label: "Mine", filters: { owner: "a@x" } },
      { label: "Everything else" },
    ]);
    expect(sections).toEqual([
      { label: "Mine", filters: { status: "Open", owner: "a@x" }, limit: 10 },
      { label: "Everything else", filters: { status: "Open" }, limit: 20 },
    ]);
  });

  it("asks each section for 10 more rows than the one before it", () => {
    const sections = linkSections({}, [{ label: "A" }, { label: "B" }, { label: "C" }]);
    expect(sections?.map((section) => section.limit)).toEqual([10, 20, 30]);
  });

  it("keeps the field's own filter when a group filters the same field", () => {
    const sections = linkSections({ company_name: "Acme" }, [
      { label: "Globex", filters: { company_name: "Globex", status: "Open" } },
    ]);
    expect(sections?.[0].filters).toEqual({ company_name: "Acme", status: "Open" });
  });

  it("is null without groups, so the list is flat", () => {
    expect(linkSections({ status: "Open" })).toBeNull();
    expect(linkSections({ status: "Open" }, [])).toBeNull();
  });

  it("is null when the field's filters are an array or a string", () => {
    const groups = [{ label: "Mine", filters: { owner: "a@x" } }];
    expect(linkSections([["status", "=", "Open"]], groups)).toBeNull();
    expect(linkSections('{"status": "Open"}', groups)).toBeNull();
  });

  it("merges no filters or an empty array as none", () => {
    const groups = [{ label: "Mine", filters: { owner: "a@x" } }];
    expect(linkSections(undefined, groups)?.[0].filters).toEqual({ owner: "a@x" });
    expect(linkSections([], groups)?.[0].filters).toEqual({ owner: "a@x" });
  });
});

describe("sectionOptions", () => {
  const sections = [
    { label: "First", filters: {}, limit: 10 },
    { label: "Second", filters: {}, limit: 20 },
    { label: "Rest", filters: {}, limit: 30 },
  ];

  it("keeps the sections in order and a record only in the first that found it", () => {
    const shown = sectionOptions(sections, [
      [option("a"), option("b")],
      [option("b"), option("c")],
      [option("a"), option("c"), option("d")],
    ]);
    expect(shown.map(({ group, options }) => [group, options.map((o) => o.value)])).toEqual([
      ["First", ["a", "b"]],
      ["Second", ["c"]],
      ["Rest", ["d"]],
    ]);
  });

  it("shows at most 10 rows in a section", () => {
    const shown = sectionOptions(sections.slice(0, 1), [rows("a", 15)]);
    expect(shown[0].options.map((o) => o.value)).toEqual(rows("a", 10).map((o) => o.value));
  });

  it("fills the next section past the rows an earlier section already shows", () => {
    const first = rows("a", 10);
    const shown = sectionOptions(sections.slice(0, 2), [first, [...first, ...rows("b", 10)]]);
    expect(shown[1].options.map((o) => o.value)).toEqual(rows("b", 10).map((o) => o.value));
  });

  it("drops a section left empty", () => {
    const shown = sectionOptions(sections, [[option("a")], [], [option("a")]]);
    expect(shown.map((section) => section.group)).toEqual(["First"]);
  });
});
