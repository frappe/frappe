import { defineAsyncComponent, type Component } from "vue";
import { setScoped } from "../../utils/scopedRegistry";
import AttachmentGalleryField from "./AttachmentGalleryField.vue";
import AutocompleteField from "./AutocompleteField.vue";
import BarcodeField from "./BarcodeField.vue";
import ButtonField from "./ButtonField.vue";
import CheckField from "./CheckField.vue";
import ColorField from "./ColorField.vue";
import DateField from "./DateField.vue";
import DatetimeField from "./DatetimeField.vue";
import DurationField from "./DurationField.vue";
import DynamicLinkField from "./DynamicLinkField.vue";
import AttachField from "./AttachField.vue";
import ImageField from "./ImageField.vue";
import HeadingField from "./HeadingField.vue";
import HtmlField from "./HtmlField.vue";
import IconField from "./IconField.vue";
import LinkField from "./LinkField.vue";
import NumberField from "./NumberField.vue";
import PasswordField from "./PasswordField.vue";
import PhoneField from "./PhoneField.vue";
import RatingField from "./RatingField.vue";
import SelectField from "./SelectField.vue";
import SignatureField from "./SignatureField.vue";
import TableField from "./TableField.vue";
import TableMultiSelectField from "./TableMultiSelectField.vue";
import TextField from "./TextField.vue";
import TextareaField from "./TextareaField.vue";
import TextEditorField from "./TextEditorField.vue";
import MarkdownEditorField from "./MarkdownEditorField.vue";
import TimeField from "./TimeField.vue";
import { NUMBER_FIELDTYPES } from "../FormLayout/formatNumber";

/** Process-global fieldtype → component registry. */
const registry = new Map<string, Component>();

const FALLBACK = "__fallback__";

export interface RegisterFieldTypeOptions {
  /**
   * `true` (default): register globally for the process.
   * `false`: register scoped to the current Vue effect scope; the previous
   * mapping auto-restores on scope dispose (component unmount). Must be called
   * synchronously in `setup`; falls back to global + warns if no active scope.
   */
  global?: boolean;
}

export function registerFieldType(
  fieldtype: string,
  component: Component,
  options: RegisterFieldTypeOptions = {}
): void {
  const { global = true } = options;

  if (!global && setScoped(registry, fieldtype, component)) return;

  if (!global) {
    console.warn(
      `[FormLayout] registerFieldType('${fieldtype}', …, { global: false }) was ` +
        `called outside a Vue effect scope (component setup), so there is nothing ` +
        `to auto-revert on. Registered globally instead.`
    );
  }
  registry.set(fieldtype, component);
}

export function getFieldComponent(fieldtype: string): Component {
  return registry.get(fieldtype) ?? registry.get(FALLBACK)!;
}

/** The fieldtypes with a control of their own: built-in ones plus app and active scoped registrations. */
export function getFieldTypes(): string[] {
  return [...registry.keys()].filter((fieldtype) => fieldtype !== FALLBACK);
}

registerFieldType("Link", LinkField);
registerFieldType("Select", SelectField);
registerFieldType("Check", CheckField);
registerFieldType("Date", DateField);
registerFieldType("Datetime", DatetimeField);
registerFieldType("Time", TimeField);

// One numeric control formats per fieldtype with lib defaults; apps register
// their own for site-accurate settings (see formatNumber.ts).
for (const t of NUMBER_FIELDTYPES) {
  registerFieldType(t, NumberField);
}

// Textarea for the plain multi-line text types.
for (const t of ["Small Text", "Text", "Long Text"]) {
  registerFieldType(t, TextareaField);
}

// Code-family types share one CodeEditorField (CodeMirror 6 writer + sanitized
// preview), with the language derived from the fieldtype/options. Loaded lazily:
// CodeMirror is heavy, and it's the only field pulling `frappe-ui/code-editor`.
const CodeEditorField = defineAsyncComponent(() => import("./CodeEditorField.vue"));

for (const t of ["Code", "JSON", "HTML Editor"]) {
  registerFieldType(t, CodeEditorField);
}

// Markdown Editor is the same editor in a form and a plain textarea in a panel row.
registerFieldType("Markdown Editor", MarkdownEditorField);

registerFieldType("Text Editor", TextEditorField);

// `Heading`/`HTML` are display-only (no value, no emit).
registerFieldType("Phone", PhoneField);
registerFieldType("Heading", HeadingField);
registerFieldType("HTML", HtmlField);

registerFieldType("Password", PasswordField);

registerFieldType("Color", ColorField);
registerFieldType("Icon", IconField);
registerFieldType("Autocomplete", AutocompleteField);
registerFieldType("Rating", RatingField);
registerFieldType("Duration", DurationField);
registerFieldType("Dynamic Link", DynamicLinkField);

// `Attach` + `Attach Image` share one single-value field (value = `file_url`
// string); `imageOnly` is derived from the fieldtype inside AttachField. `Image`
// is display-only, mirroring the URL of the sibling field named in `options`.
// Multi-file lives in the AttachmentsList consumer, never as a fieldtype.
registerFieldType("Attach", AttachField);
registerFieldType("Attach Image", AttachField);
registerFieldType("Image", ImageField);
// `Attachment Gallery` holds no value: it shows the record's files, which it loads itself.
registerFieldType("Attachment Gallery", AttachmentGalleryField);

// Both store what desk's controls store: a PNG data URL, and JsBarcode's SVG markup. The pad and
// JsBarcode load on first use, so the controls themselves stay light.
registerFieldType("Signature", SignatureField);
registerFieldType("Barcode", BarcodeField);

// Lazy: its inlined map images would bloat every record page.
const GeolocationField = defineAsyncComponent(() => import("./GeolocationField.vue"));

registerFieldType("Geolocation", GeolocationField);

// `Button` carries no value: its click rides the node's `ui.on.click` (schema- or
// decorate-supplied — see ButtonField). An undecorated Button is inert; apps can
// also register a richer override for the fieldtype.
registerFieldType("Button", ButtonField);

// Grid cells reuse this same registry, so app field overrides apply inside too.
registerFieldType("Table", TableField);

registerFieldType("Table MultiSelect", TableMultiSelectField);

// buildLayoutFromMeta marks `Read Only` as `readOnly`, which TextField disables.
registerFieldType("Read Only", TextField);

registerFieldType("Data", TextField);

registerFieldType(FALLBACK, TextField);
