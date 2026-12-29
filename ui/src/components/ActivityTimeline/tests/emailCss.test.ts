// An email iframe gets only the host CSS an email can use, not every app rule.
import { afterEach, describe, expect, it, vi } from "vitest";
import { combineMedia, filterRules, getEmailCss, isEmailSelector } from "../emailCss";

afterEach(() => {
  document.head.innerHTML = "";
});

function addStyle(css: string) {
  const style = document.createElement("style");
  style.textContent = css;
  document.head.appendChild(style);
  return style.sheet as CSSStyleSheet;
}

describe("isEmailSelector", () => {
  it("keeps the prose-f typography and the email wrapper", () => {
    expect(isEmailSelector(".prose-f :where(a):not(:where(.not-prose *))")).toBe(true);
    expect(isEmailSelector("[data-theme='dark'] .prose-f")).toBe(true);
    expect(isEmailSelector(".email-content > :first-child")).toBe(true);
  });

  it("keeps resets and theme variables", () => {
    expect(isEmailSelector("*, ::before, ::after")).toBe(true);
    expect(isEmailSelector("h1, h2, h3")).toBe(true);
    expect(isEmailSelector(":root")).toBe(true);
    expect(isEmailSelector("[data-theme='dark']")).toBe(true);
    expect(isEmailSelector('input:where([type="button"])')).toBe(true);
  });

  it("keeps element rules whose class is only an exclusion inside :not()", () => {
    expect(isEmailSelector("p:not(:where(.prose, .ProseMirror) *)")).toBe(true);
    expect(isEmailSelector(".card:not(.open)")).toBe(false);
  });

  it("drops utility and component rules", () => {
    expect(isEmailSelector(".hidden")).toBe(false);
    expect(isEmailSelector(".prose-f-sm")).toBe(false);
    expect(isEmailSelector("#app")).toBe(false);
    expect(isEmailSelector('[data-slot="content"][data-state="open"]')).toBe(false);
    expect(isEmailSelector("[data-v-1690a3e3]")).toBe(false);
  });
});

describe("filterRules", () => {
  it("keeps the email's rules, inside media queries too", () => {
    const sheet = addStyle(
      ":root { --ink: #111; } .flex { display: flex; } @media (min-width: 640px) { .prose-f { font-size: 15px; } .grid { display: grid; } }"
    );
    const css = filterRules(sheet.cssRules, "http://site.test/");

    expect(css).toContain("--ink");
    expect(css).toContain("@media (min-width: 640px)");
    expect(css).toContain(".prose-f");
    expect(css).not.toContain(".flex");
    expect(css).not.toContain(".grid");
  });
});

describe("filterRules with @import", () => {
  class FakeImportRule {
    media = { mediaText: "print" };
    layerName = null;
    supportsText = null;
    constructor(
      public href: string,
      public styleSheet: { href: string; cssRules: CSSRuleList } | null
    ) {}
  }

  it("follows a readable import and keeps an unreadable one as it is", () => {
    vi.stubGlobal("CSSImportRule", FakeImportRule);
    const readable = new FakeImportRule("same.css", {
      href: "http://site.test/same.css",
      cssRules: addStyle(".prose-f { color: red; } .flex { display: flex; }").cssRules,
    });
    const unreadable = new FakeImportRule("fonts.css", {
      href: "https://fonts.test/fonts.css",
      get cssRules(): CSSRuleList {
        throw new DOMException("cross-origin");
      },
    });
    const imports: string[] = [];

    const css = filterRules([readable, unreadable] as unknown as CSSRule[], "https://fonts.test/", imports);
    expect(css).toContain("@media print{.prose-f");
    expect(css).not.toContain(".flex");
    expect(imports).toEqual(['@import url("https://fonts.test/fonts.css") print;']);

    // the condition of the sheet it leaves goes with it
    imports.length = 0;
    filterRules([unreadable] as unknown as CSSRule[], "https://fonts.test/", imports, "(min-width: 600px)");
    expect(imports).toEqual(['@import url("https://fonts.test/fonts.css") print and (min-width: 600px);']);
    vi.unstubAllGlobals();
  });

  it("combines media query lists, media type first", () => {
    expect(combineMedia("", "print")).toBe("print");
    expect(combineMedia("all", "print")).toBe("print");
    expect(combineMedia("(min-width: 600px)", "print")).toBe("print and (min-width: 600px)");
    expect(combineMedia("screen, print", "(min-width: 600px)")).toBe(
      "screen and (min-width: 600px), print and (min-width: 600px)"
    );
    expect(combineMedia("print", "print")).toBe("print");
    expect(combineMedia("print and (min-width: 600px)", "print and (color)")).toBe(
      "print and (min-width: 600px) and (color)"
    );
    expect(combineMedia("screen, print", "print")).toBe("print");
    expect(combineMedia("screen", "print")).toBe("not all");
  });
});

describe("getEmailCss", () => {
  it("reuses a sheet's CSS while its rules stay the same", () => {
    const sheet = addStyle(":root { --ink: #111; }");
    const first = getEmailCss().css;

    expect(getEmailCss().css).toBe(first);
    sheet.insertRule(".prose-f { color: var(--ink); }", 1);
    expect(getEmailCss().css).toContain(".prose-f");
  });

  it("keeps a sheet's media condition and skips disabled sheets", () => {
    // happy-dom leaves sheet.media empty for <style media>
    Object.defineProperty(addStyle("p { color: red; }"), "media", { value: { mediaText: "print" } });
    addStyle("h1 { color: blue; }").disabled = true;

    const { css } = getEmailCss();
    expect(css).toContain("@media print");
    expect(css).not.toContain("h1");
  });
});
