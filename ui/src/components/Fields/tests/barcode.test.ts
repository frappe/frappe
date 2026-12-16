// A Barcode value stays what desk stores: the svg JsBarcode draws, marked with its code; a raw code reads as itself.
import { beforeAll, describe, expect, it } from "vitest";
import {
  barcodeHeight,
  barcodeMarkup,
  barcodeSettings,
  barcodeValue,
  formatName,
  invalidBarcodeMessage,
  isBarcodeMarkup,
  loadJsBarcode,
  readBarcode,
} from "../barcode";
import type { JsBarcode } from "../barcode";

/** Markup as desk stores it, for "8901234567890" as EAN-13 (bars cut short). */
const DESK_MARKUP =
  '<svg height="88px" width="100%" x="0px" y="0px" viewBox="0 0 341 88" ' +
  'xmlns="http://www.w3.org/2000/svg" version="1.1" style="transform: translate(0,0)" ' +
  'data-barcode-value="8901234567890"><rect x="0" y="0" width="341" height="88" ' +
  'style="fill:#ffffff;"></rect></svg>';

let jsBarcode: JsBarcode;

beforeAll(async () => {
  // happy-dom has no canvas; with no text width JsBarcode falls back to 0, as it does in any such browser.
  HTMLCanvasElement.prototype.getContext = (() => ({
    measureText: () => undefined,
  })) as unknown as HTMLCanvasElement["getContext"];
  jsBarcode = await loadJsBarcode();
});

describe("readBarcode", () => {
  it("reads the code out of desk's markup", () => {
    expect(readBarcode(DESK_MARKUP)).toBe("8901234567890");
  });

  it("reads a raw code, set by a script or import, as itself", () => {
    expect(readBarcode("ABC-123")).toBe("ABC-123");
    expect(readBarcode(null)).toBe("");
  });

  it("reads no code from markup without one, and runs nothing in it", () => {
    const hostile = '<svg><image href="x" onerror="window.ran = true"/></svg>';
    expect(readBarcode(hostile)).toBe("");
    expect((window as { ran?: boolean }).ran).toBeUndefined();
  });
});

describe("barcodeSettings", () => {
  it("starts from desk's defaults", () => {
    expect(barcodeSettings(undefined, "1").options).toEqual({
      fontSize: "16",
      width: "3",
      height: "50",
    });
  });

  it("picks EAN-8 for an 8-character code and EAN-13 otherwise", () => {
    const options = JSON.stringify({ format: "EAN" });
    expect(barcodeSettings(options, "96385074").options.format).toBe("EAN8");
    expect(barcodeSettings(options, "8901234567890").options.format).toBe(
      "EAN13",
    );
  });

  it("takes the companion field out of the options", () => {
    const settings = barcodeSettings(
      JSON.stringify({ valueField: "code", height: 40 }),
      "1",
    );
    expect(settings.valueField).toBe("code");
    expect(settings.options).toEqual({
      fontSize: "16",
      width: "3",
      height: 40,
    });
  });

  it("ignores options that are not a JSON object", () => {
    expect(barcodeSettings("EAN", "1").options.format).toBeUndefined();
    expect(barcodeSettings("[1]", "1").options).toEqual(
      barcodeSettings("", "1").options,
    );
  });
});

describe("barcodeMarkup", () => {
  it("is desk's markup: an svg marked with the code, full width, that reads back", () => {
    const options = barcodeSettings(
      JSON.stringify({ format: "EAN" }),
      "8901234567890",
    ).options;
    const markup = barcodeMarkup(jsBarcode, "8901234567890", options);
    expect(markup.startsWith("<svg")).toBe(true);
    expect(isBarcodeMarkup(markup)).toBe(true);
    const svg = new DOMParser()
      .parseFromString(markup, "text/html")
      .querySelector("svg")!;
    expect(svg.getAttribute("data-barcode-value")).toBe("8901234567890");
    expect(svg.getAttribute("width")).toBe("100%");
    expect(svg.querySelectorAll("rect").length).toBeGreaterThan(10);
    expect(readBarcode(markup)).toBe("8901234567890");
  });
});

describe("barcodeValue", () => {
  const ean = barcodeSettings(
    JSON.stringify({ format: "EAN" }),
    "89012",
  ).options;

  it("stores the markup for a valid code", () => {
    expect(barcodeValue(jsBarcode, "ABC-123", {}).value).toMatch(
      /^<svg[^>]*data-barcode-value="ABC-123"/,
    );
  });

  it("keeps the typed text, with the format's error, for an invalid code", () => {
    expect(barcodeValue(jsBarcode, "89012", ean)).toEqual({
      value: "89012",
      error: "Not a valid EAN-13 code.",
    });
  });

  it("stores nothing for an empty code, and the raw text without JsBarcode", () => {
    expect(barcodeValue(jsBarcode, "", ean)).toEqual({ value: null });
    expect(barcodeValue(null, "89012", ean)).toEqual({ value: "89012" });
  });
});

describe("names and sizes", () => {
  it("names formats as people write them", () => {
    expect(formatName("EAN13")).toBe("EAN-13");
    expect(formatName("CODE128B")).toBe("Code 128 B");
    expect(formatName("UPCE")).toBe("UPC-E");
    expect(formatName("codabar")).toBe("codabar");
    expect(invalidBarcodeMessage(undefined)).toBe("Not a valid barcode.");
  });

  it("keeps the height JsBarcode draws with desk's defaults", () => {
    const options = barcodeSettings(undefined, "1").options;
    const markup = barcodeMarkup(jsBarcode, "ABC", options);
    expect(markup).toContain(`height="${barcodeHeight(options)}px"`);
    expect(barcodeHeight({ ...options, displayValue: false })).toBe(70);
  });
});
