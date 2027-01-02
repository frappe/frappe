import { describe, expect, it } from "vitest";
import {
  COLUMNS,
  SHOWN_LIMIT,
  iconLabel,
  iconRows,
  iconSections,
} from "../iconSections";
import { COMMON_ICONS } from "../iconSource";
import { fromLucideName, toLucideName } from "../iconName";

const LUCIDE = [...new Set(["mail-open", "email", ...COMMON_ICONS])];

describe("iconSections", () => {
  it("offers the common set with no search, unlabelled when the site has no Custom Icons", () => {
    expect(iconSections("", { lucide: LUCIDE, custom: [] })).toEqual({
      sections: [{ label: undefined, icons: COMMON_ICONS }],
      hidden: 0,
    });
  });

  it("puts every Custom Icon first, then the common Lucide set", () => {
    const { sections } = iconSections("", {
      lucide: LUCIDE,
      custom: ["acme-logo", "acme-mail"],
    });
    expect(sections.map((section) => section.label)).toEqual([
      "Custom",
      "Lucide",
    ]);
    expect(sections[0].icons).toEqual(["acme-logo", "acme-mail"]);
    expect(sections[1].icons).toEqual(COMMON_ICONS);
  });

  it("shows a Custom Icon that shares a common name only once, under Custom", () => {
    const shared = COMMON_ICONS[0];
    for (const query of ["", shared]) {
      const { sections } = iconSections(query, { lucide: [], custom: [shared] });
      const shown = sections.flatMap((section) => section.icons);
      expect(shown.filter((name) => name === shared)).toEqual([shared]);
      expect(sections[0]).toEqual({ label: "Custom", icons: [shared] });
    }
  });

  it("searches every icon, names that start with the search first", () => {
    const { sections } = iconSections("mail", {
      lucide: LUCIDE,
      custom: ["acme-mail"],
    });
    expect(sections).toEqual([
      { label: "Custom", icons: ["acme-mail"] },
      { label: "Lucide", icons: ["mail", "mail-open", "email"] },
    ]);
  });

  it("reads spaces as the hyphens in a name", () => {
    expect(
      iconSections(" Map Pin ", { lucide: LUCIDE, custom: [] }).sections[0]
        .icons
    ).toEqual(["map-pin"]);
  });

  it("drops a section the search leaves empty", () => {
    const { sections } = iconSections("inbox", {
      lucide: LUCIDE,
      custom: ["acme-logo"],
    });
    expect(sections).toEqual([{ label: "Lucide", icons: ["inbox"] }]);
  });

  it("shows at most the limit and counts the rest", () => {
    const many = Array.from(
      { length: SHOWN_LIMIT + 10 },
      (_, index) => `shape-${index}`
    );
    const { sections, hidden } = iconSections("shape", {
      lucide: many,
      custom: [],
    });
    expect(sections[0].icons).toHaveLength(SHOWN_LIMIT);
    expect(hidden).toBe(10);
  });

  it("searches the common set while the sprite loads", () => {
    expect(
      iconSections("mail", { lucide: [], custom: [] }).sections[0].icons
    ).toEqual(["mail"]);
  });
});

describe("iconRows", () => {
  it("starts each section on a new row", () => {
    const custom = ["a", "b", "c"];
    const lucide = Array.from(
      { length: COLUMNS + 2 },
      (_, index) => `l${index}`
    );
    const rows = iconRows([
      { label: "Custom", icons: custom },
      { label: "Lucide", icons: lucide },
    ]);
    expect(rows.map((row) => row.length)).toEqual([3, COLUMNS, 2]);
  });
});

describe("icon names", () => {
  it("reads a name as words", () =>
    expect(iconLabel("share-2")).toBe("share 2"));

  it("turns frappe-ui's lucide- class names into the bare names a field stores, and back", () => {
    expect(fromLucideName("lucide-mail")).toBe("mail");
    expect(fromLucideName("mail")).toBe("mail");
    expect(toLucideName("mail")).toBe("lucide-mail");
    expect(toLucideName("lucide-mail")).toBe("lucide-mail");
  });
});
