// A grouped Link's sections: one search per group, each record in the first section that found it.
import { describe, expect, it } from "vitest";
import { linkSections, sectionOptions } from "../linkSections";

const option = (value: string) => ({ label: value, value });

describe("linkSections", () => {
  it("merges the field's filters into each group's, in the groups' order", () => {
    const sections = linkSections({ status: "Open" }, [
      { label: "Mine", filters: { owner: "a@x" } },
      { label: "Everything else" },
    ]);
    expect(sections).toEqual([
      { label: "Mine", filters: { status: "Open", owner: "a@x" } },
      { label: "Everything else", filters: { status: "Open" } },
    ]);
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
    { label: "First", filters: {} },
    { label: "Second", filters: {} },
    { label: "Rest", filters: {} },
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

  it("drops a section left empty", () => {
    const shown = sectionOptions(sections, [[option("a")], [], [option("a")]]);
    expect(shown.map((section) => section.group)).toEqual(["First"]);
  });
});
