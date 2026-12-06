/** One row of a picker sheet. */
export interface PickerSheetOption {
  label: string;
  value: string;
  description?: string;
}

/** A run of rows under an optional heading, such as one of a Link's `groups`. */
export interface PickerSheetSection {
  label?: string;
  options: PickerSheetOption[];
}
