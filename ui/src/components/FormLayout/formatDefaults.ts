/**
 * Site-default resolver for `FormLayout`'s field components: lib fallback → desk boot's
 * `window.sysdefaults` → `setFormatDefaults` override. Per-field meta beats all three.
 */
import { shallowRef } from "vue";
import { DEFAULT_NUMBER_FORMAT, DEFAULT_ROUNDING_METHOD } from "./formatNumber";

/** snake_case to mirror Frappe's own names, so `window.sysdefaults` passes straight through. */
export interface FormatDefaults {
  number_format?: string;
  /** ISO currency code, or null/absent when the site has none. */
  currency?: string | null;
  currency_precision?: number | string;
  float_precision?: number | string;
  rounding_method?: string;
  date_format?: string;
  time_format?: string;
}

/** Lib fallbacks — what formatting resolves to with no boot and no override. */
const LIB_FALLBACK = {
  number_format: DEFAULT_NUMBER_FORMAT,
  rounding_method: DEFAULT_ROUNDING_METHOD,
  // ISO, as frappe-ui's pickers show a date with no format; an app that boots `sysdefaults` gets the user's.
  date_format: "yyyy-mm-dd",
} satisfies FormatDefaults;

/** frappe-ui's own time looks, kept while the boot gives no `time_format`. */
const PICKER_TIME = "HH:mm";
const PICKER_DATETIME_TIME = "HH:mm:ss";

/**
 * App/test override, layered over the boot read. Reactive so a `setFormatDefaults()`
 * after fields render re-triggers the computeds that read `getFormatDefaults()`.
 */
const override = shallowRef<FormatDefaults>({});

/** Drop `undefined` / `null` / `''` so a blank boot value can't clobber a fallback. */
function defined(o: FormatDefaults): FormatDefaults {
  const out: Record<string, unknown> = {};
  for (const k in o) {
    const v = (o as Record<string, unknown>)[k];
    if (v !== undefined && v !== null && v !== "") out[k] = v;
  }
  return out as FormatDefaults;
}

/** Desk boot's `window.sysdefaults`; `{}` with no `window` or no boot. */
function readBootDefaults(): FormatDefaults {
  if (typeof window === "undefined") return {};
  return (window as unknown as { sysdefaults?: FormatDefaults }).sysdefaults ?? {};
}

/** Resolve active defaults: lib fallback → boot → app override. */
export function getFormatDefaults(): FormatDefaults & typeof LIB_FALLBACK {
  // Reading `override.value` registers the reactive dep so callers re-run on override change.
  return {
    ...LIB_FALLBACK,
    ...defined(readBootDefaults()),
    ...defined(override.value),
  };
}

/**
 * Override the framework defaults (merged over prior overrides). Unspecified keys
 * keep falling through to the boot/fallback.
 */
export function setFormatDefaults(partial: FormatDefaults): void {
  // Fresh object so the shallowRef triggers (mutating in place wouldn't).
  override.value = { ...override.value, ...partial };
}

/** Clear all overrides (test isolation — restores the boot/fallback path). */
export function resetFormatDefaults(): void {
  override.value = {};
}

/** dayjs display formats for the user's `date_format` and `time_format`, shared by the pickers and `displayValue`. */
export function dateTimeFormats(): { date: string; time: string; datetime: string } {
  const d = getFormatDefaults();
  // Frappe's `dd-mm-yyyy` is dayjs's `DD-MM-YYYY`; a `time_format` is already dayjs.
  const date = d.date_format.toUpperCase();
  return {
    date,
    time: d.time_format ?? PICKER_TIME,
    datetime: `${date} ${d.time_format ?? PICKER_DATETIME_TIME}`,
  };
}

/** Decimal places for a numeric field: its own `precision`, else the site's, else `undefined`. */
export function resolvePrecision(field: {
  fieldtype?: string;
  precision?: number | null;
}): number | undefined {
  if (field.fieldtype === "Int" || field.fieldtype === "Long Int") return undefined;
  if (field.precision != null) return field.precision;
  const d = getFormatDefaults();
  const site = field.fieldtype === "Currency" ? d.currency_precision : d.float_precision;
  if (site == null || site === "") return undefined;
  const n = Number(site);
  return Number.isNaN(n) ? undefined : n;
}
