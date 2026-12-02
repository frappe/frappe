// Fields — the shared, fieldtype-aware value-input components plus the registry
// that dispatches a fieldtype to its control. Consumed by both `FormLayout`
// (form fields) and the ListView `Filter` / `Quick Filter` controls, so neither
// reaches across a module boundary for the other's value inputs (ADR-0004).
export { registerFieldType, getFieldComponent } from "./fieldTypes";
export type { RegisterFieldTypeOptions } from "./fieldTypes";

export { fieldtypeToLanguage } from "./fieldtypeToLanguage";

// The field contract every value-input satisfies, plus the form-context
// injection keys the deep-injection inputs (Table/Number/Image/DynamicLink) read.
export type {
  FieldMeta,
  FieldComponentProps,
  FieldComponentEmits,
  FieldAddress,
  FieldError,
} from "./types";
export {
  DocKey,
  FieldErrorsKey,
  LinkTitlesKey,
  ParentDocKey,
  UpdateKey,
  fieldErrorKey,
} from "./types";

// Buttons a host places on a field's value (Email, Call), drawn by `FieldActionButtons`.
export type { FieldAction, FieldActions, FieldRecord } from "./types";
export { FieldActionsKey } from "./types";
export { default as FieldActionButtons } from "./FieldActionButtons.vue";
export { isEmailField } from "./dataOptions";

// The box a side panel or form row draws its control in: hover and focus looks.
export { default as FieldBox } from "./FieldBox.vue";
