/**
 * @vitest-environment jsdom
 */

import { describe, expect, it } from "vitest";
import { fitFixedWidths } from "../utils";

function fit(html: string): HTMLElement {
  const root = document.createElement("div");
  root.innerHTML = html;
  fitFixedWidths(root);
  return root.firstElementChild as HTMLElement;
}

describe("fitFixedWidths", () => {
  it("lets a wide box shrink, up to the width it asked for", () => {
    for (const html of [
      '<table width="600"></table>',
      '<table style="width: 600px"></table>',
      '<div style="width: 600px; min-width: 600px"></div>',
    ]) {
      const { width, maxWidth, minWidth } = fit(html).style;
      expect([width, maxWidth, minWidth]).toEqual(["100%", "600px", ""]);
    }
  });

  it("lets a table size its wide cells", () => {
    const cell = fit(
      '<table><tr><td width="600"></td></tr></table>'
    ).querySelector("td")!;
    expect(cell.style.width).toBe("auto");
  });

  it("keeps a narrower max-width the email set", () => {
    expect(
      fit('<div style="width: 600px; max-width: 480px"></div>').style.maxWidth
    ).toBe("480px");
  });

  it("never grows a box past its own width", () => {
    for (const maxWidth of ["100%", "900px"]) {
      const box = fit(
        `<div style="width: 600px; max-width: ${maxWidth}"></div>`
      );
      expect(box.style.maxWidth).toBe("600px");
    }
  });

  it("leaves small, percentage and unset widths alone", () => {
    for (const html of [
      '<table width="32"></table>',
      '<table width="100%"></table>',
      '<div style="width: 100%;"></div>',
      "<div></div>",
    ]) {
      expect(fit(html).outerHTML).toBe(html);
    }
  });
});
