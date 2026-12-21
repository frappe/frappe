import { translate as __ } from "../../utils/translate";

/** JsBarcode's call: draws `code` into `element`, and throws when the code does not fit the format. */
export type JsBarcode = (
  element: Element,
  code: string,
  options?: BarcodeOptions,
) => unknown;

export type BarcodeOptions = Record<string, unknown>;

/** What a Barcode field's options say: JsBarcode's options, and the field that also gets the raw code. */
export interface BarcodeSettings {
  options: BarcodeOptions;
  valueField?: string;
}

/** What the field stores for a code: desk's markup, or the typed text with an error when it is not a valid code. */
export interface BarcodeValue {
  value: string | null;
  error?: string;
}

const SVG_NAMESPACE = "http://www.w3.org/2000/svg";

/** Desk's defaults, as strings as desk passes them; JsBarcode reads numbers out of strings. */
const DESK_OPTIONS = { fontSize: "16", width: "3", height: "50" };

/** JsBarcode's own defaults, for the space the bars will take before they are drawn. */
const JSBARCODE_MARGIN = 10;
const JSBARCODE_TEXT_MARGIN = 2;

let loaded: JsBarcode | null = null;
let loading: Promise<JsBarcode> | null = null;

/** Loads JsBarcode once; every Barcode field shares the one load. */
export function loadJsBarcode(): Promise<JsBarcode> {
  loading ??= import("jsbarcode").then((module) => {
    loaded = ((module as { default?: JsBarcode }).default ??
      module) as JsBarcode;
    return loaded;
  });
  loading.catch(() => (loading = null));
  return loading;
}

/** JsBarcode when it has loaded, so a field opened again draws in its first frame. */
export function loadedJsBarcode(): JsBarcode | null {
  return loaded;
}

/** Whether a stored value is desk's markup rather than a raw code a script or import set. */
export function isBarcodeMarkup(value: unknown): value is string {
  return typeof value === "string" && value.startsWith("<svg");
}

/** The code in a stored value: desk markup's `data-barcode-value`, else the stored text itself. */
export function readBarcode(value: unknown): string {
  if (value == null) return "";
  if (!isBarcodeMarkup(value)) return String(value);
  // An inert document: nothing in it runs or loads.
  const svg = new DOMParser()
    .parseFromString(value, "text/html")
    .querySelector("svg");
  return svg?.getAttribute("data-barcode-value") ?? "";
}

/** Desk's options for a code: its defaults, then the field's options JSON, with `EAN` picked by length. */
export function barcodeSettings(
  fieldOptions: string | undefined,
  code: string,
): BarcodeSettings {
  const { valueField, ...custom } = parseOptions(fieldOptions);
  const options: BarcodeOptions = { ...DESK_OPTIONS, ...custom };
  if (options.format === "EAN")
    options.format = code.length === 8 ? "EAN8" : "EAN13";
  return {
    options,
    valueField: typeof valueField === "string" ? valueField : undefined,
  };
}

function parseOptions(fieldOptions: string | undefined): BarcodeOptions {
  if (!fieldOptions) return {};
  try {
    const parsed = JSON.parse(fieldOptions);
    return parsed && typeof parsed === "object" && !Array.isArray(parsed)
      ? parsed
      : {};
  } catch {
    return {};
  }
}

/** Desk's stored markup for a code: the svg JsBarcode draws, marked with the code and full width. */
export function barcodeMarkup(
  jsBarcode: JsBarcode,
  code: string,
  options: BarcodeOptions,
): string {
  const svg = document.createElementNS(SVG_NAMESPACE, "svg");
  svg.setAttribute("height", "80");
  jsBarcode(svg, code, options);
  svg.setAttribute("data-barcode-value", code);
  svg.setAttribute("width", "100%");
  return svg.outerHTML;
}

/** The value to store for typed text: null when empty, the raw text when JsBarcode is missing or rejects it. */
export function barcodeValue(
  jsBarcode: JsBarcode | null,
  code: string,
  options: BarcodeOptions,
): BarcodeValue {
  if (!code) return { value: null };
  if (!jsBarcode) return { value: code };
  try {
    return { value: barcodeMarkup(jsBarcode, code, options) };
  } catch {
    return { value: code, error: invalidBarcodeMessage(options.format) };
  }
}

/** "Not a valid EAN-13 code." for a set format, else "Not a valid barcode." */
export function invalidBarcodeMessage(format: unknown): string {
  if (typeof format !== "string" || !format) return __("Not a valid barcode.");
  return __("Not a valid {0} code.", [formatName(format)]);
}

/** A JsBarcode format as people write it: `EAN13` is EAN-13, `CODE128` is Code 128, `UPCE` is UPC-E. */
export function formatName(format: string): string {
  const code = /^CODE(\d+)([ABC]?)$/i.exec(format);
  if (code)
    return [`Code ${code[1]}`, code[2].toUpperCase()].filter(Boolean).join(" ");
  if (/^UPCE$/i.test(format)) return "UPC-E";
  const numbered = /^(EAN|ITF|MSI)(\d+)$/i.exec(format);
  if (numbered) return `${numbered[1].toUpperCase()}-${numbered[2]}`;
  return format;
}

/** The height JsBarcode's svg will take, so the space is kept while it loads. */
export function barcodeHeight(options: BarcodeOptions): number {
  const number = (value: unknown, fallback: number) =>
    Number.isFinite(Number(value)) && value !== "" && value != null
      ? Number(value)
      : fallback;
  const margin = number(options.margin, JSBARCODE_MARGIN);
  const text =
    options.displayValue === false || options.displayValue === "false"
      ? 0
      : number(options.fontSize, 20) +
        number(options.textMargin, JSBARCODE_TEXT_MARGIN);
  return (
    number(options.height, 100) +
    text +
    number(options.marginTop, margin) +
    number(options.marginBottom, margin)
  );
}
