/**
 * @vitest-environment jsdom
 */

import { describe, expect, it, vi } from "vitest";
import { fitFixedWidths } from "../utils";

function fit(html: string): HTMLElement {
  const root = document.createElement("div");
  root.innerHTML = html;
  fitFixedWidths(root);
  return root.firstElementChild as HTMLElement;
}

describe("fitFixedWidths", () => {
  it("lets a wide box shrink, but never grow past its own width", () => {
    // jsdom drops min(), so watch what is set
    const setWidth = vi.spyOn(CSSStyleDeclaration.prototype, "width", "set");
    for (const html of [
      '<table width="600"></table>',
      '<table style="width: 600px"></table>',
      '<div style="width: 600px; min-width: 600px"></div>',
    ]) {
      expect(fit(html).style.minWidth).toBe("");
      expect(setWidth).toHaveBeenLastCalledWith("min(100%, 600px)");
    }
    setWidth.mockRestore();
  });

  it("lets a table size its wide cells", () => {
    const cell = fit(
      '<table><tr><td width="600"></td></tr></table>'
    ).querySelector("td")!;
    expect(cell.style.width).toBe("auto");
  });

  it("keeps the max-width the email set", () => {
    for (const maxWidth of ["480px", "50%", "100%"]) {
      const box = fit(
        `<div style="width: 600px; max-width: ${maxWidth}"></div>`
      );
      expect(box.style.maxWidth).toBe(maxWidth);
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
