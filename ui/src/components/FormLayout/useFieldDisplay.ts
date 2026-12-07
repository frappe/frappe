import { inject } from "vue";
import { displayValue } from "./displayValue";
import { dateTimeFormats, getFormatDefaults, resolvePrecision } from "./formatDefaults";
import { resolveFieldCurrency } from "./resolveCurrency";
import type { RecordContext } from "./pickSiblingValue";
import { LinkTitlesKey } from "../Fields/types";
import type { FieldMeta } from "../Fields/types";

/** Formats `value` of `field` for display; see `useFieldDisplay`. */
export type FieldDisplay = (
  field: FieldMeta,
  value: unknown,
  records?: RecordContext,
  /** A Date, Time or Datetime field's own dayjs format, as a host hands its picker in `ui.props.format`. */
  format?: string
) => string;

/** `displayValue` bound to the site's format defaults, a Currency field's currency and link titles. */
export function useFieldDisplay(): FieldDisplay {
  const titles = inject(LinkTitlesKey, null);
  return (field, value, records = {}, format) => {
    const defaults = getFormatDefaults();
    const formats = { ...dateTimeFormats(), ...ownFormat(field.fieldtype, format) };
    return displayValue(value, field, {
      precision: resolvePrecision(field),
      currency:
        field.fieldtype === "Currency"
          ? resolveFieldCurrency(field.options, {
              ...records,
              defaultCurrency: defaults.currency,
            })
          : undefined,
      numberFormat: defaults.number_format,
      roundingMethod: defaults.rounding_method,
      dateFormat: formats.date,
      timeFormat: formats.time,
      datetimeFormat: formats.datetime,
      doc: records.row ?? records.doc ?? undefined,
      linkTitles: titles?.value,
    });
  };
}

function ownFormat(fieldtype: string, format: string | undefined) {
  if (!format) return {};
  if (fieldtype === "Date") return { date: format };
  if (fieldtype === "Time") return { time: format };
  if (fieldtype === "Datetime") return { datetime: format };
  return {};
}
