// Fields — the shared, fieldtype-aware value-input components plus the registry
// that dispatches a fieldtype to its control. Consumed by both `FormLayout`
// (form fields) and the ListView `Filter` / `Quick Filter` controls, so neither
// reaches across a module boundary for the other's value inputs (ADR-0004).
export { registerFieldType, getFieldComponent, getFieldTypes } from "./fieldTypes";
export type { RegisterFieldTypeOptions } from "./fieldTypes";

export { fieldtypeToLanguage } from "./fieldtypeToLanguage";
export { focusField } from "./focusField";
export { drawsReadValue } from "./readView";
export { default as ReadOnlyField } from "./ReadOnlyField.vue";
export { default as ReadValue } from "./ReadValue.vue";
export { LINE_HEIGHT, MAX_HEIGHT, MAX_LINES, PADDING, useTextareaGrow } from "./useTextareaGrow";
export { default as FieldDescription } from "./FieldDescription.vue";
export { descriptionText } from "./fieldDescription";
export { dataHref, groupIban } from "./dataOptions";
export type { DataHref } from "./dataOptions";
export { default as DataOpenLink } from "./DataOpenLink.vue";
export { default as ColorSwatch } from "./ColorSwatch.vue";

// Buttons a host places on a field's value (Email, Call), drawn by `FieldActionButtons`.
export type { FieldAction, FieldActions, FieldRecord } from "./types";
export { FieldActionsKey, isEmailField, isPhoneField } from "./types";
export { default as FieldActionButtons } from "./FieldActionButtons.vue";

// The field contract every value-input satisfies, plus the form-context
// injection keys the deep-injection inputs (Table/Number/Image/DynamicLink) read.
export type {
  OptionChoice,
  FieldMeta,
  FieldComponentProps,
  FieldComponentEmits,
  FieldAddress,
  FieldError,
  CodeError,
} from "./types";
export {
  CodeErrorsKey,
  DocKey,
  FieldErrorsKey,
  FieldLabelKey,
  LinkTitlesKey,
  ParentDocKey,
  TableSettingsKey,
  UpdateKey,
  fieldErrorKey,
  markedFieldnames,
} from "./types";

// The box a side panel or form row draws its control in: hover and focus looks.
export { default as FieldBox } from "./FieldBox.vue";

// Pickers: a Link value's mark and record address, and the host's Create and record pages.
export { default as LinkMark } from "./LinkMark.vue";
export { useLinkMark } from "./useLinkMark";
export { useRecordLink } from "./useRecordLink";
export { useDynamicLinkType } from "./useDynamicLinkType";
export { default as SelectedChip } from "../TableMultiSelect/SelectedChip.vue";
export type { CreateRecord, LinkMarkSource, RecordLink } from "./types";
export { CreateRecordKey, LinkMarksKey, RecordLinkKey } from "./types";
