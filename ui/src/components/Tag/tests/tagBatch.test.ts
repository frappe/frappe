import { describe, expect, it } from "vitest";
import { colorToken, TAG_COLOR_NAMES } from "../colors";
import { diffTags, parseTags } from "../tagBatch";

describe("parseTags", () => {
  it("splits _user_tags, dropping blanks and duplicates", () => {
    expect(parseTags(",bug, urgent,,bug")).toEqual(["bug", "urgent"]);
    expect(parseTags(null)).toEqual([]);
  });
});

describe("diffTags", () => {
  const known = new Set(["bug", "urgent", "vip"]);

  it("sends nothing when the session changed nothing", () => {
    expect(diffTags(["bug"], ["bug"], known)).toEqual({
      added: [],
      removed: [],
    });
  });

  it("puts a create, an add and a remove in one batch", () => {
    const batch = diffTags(
      ["bug", "urgent"],
      ["bug", "vip", "billing"],
      known,
      {
        billing: "Teal",
      },
    );
    expect(batch).toEqual({
      added: [{ name: "vip" }, { name: "billing", color: "Teal" }],
      removed: ["urgent"],
    });
  });

  it("re-adds a still-applied tag of another app so it joins this app", () => {
    expect(diffTags(["desk-only"], ["desk-only"], known)).toEqual({
      added: [{ name: "desk-only" }],
      removed: [],
    });
  });

  it("does not claim a tag of another app that the session removed", () => {
    expect(diffTags(["desk-only"], [], known)).toEqual({
      added: [],
      removed: ["desk-only"],
    });
  });
});

describe("colorToken", () => {
  it("maps every stored colour and falls back to Gray", () => {
    for (const name of TAG_COLOR_NAMES)
      expect(colorToken(name)).toMatch(/^bg-surface-/);
    expect(colorToken("Nope")).toBe(colorToken("Gray"));
    expect(colorToken(undefined)).toBe(colorToken("Gray"));
  });
});
