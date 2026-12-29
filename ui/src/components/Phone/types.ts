import type { InputLabelingProps, InputSize, InputVariant } from "../types";

/** `ghost` draws no box and no divider, for a host that draws its own, such as a grid cell. */
export type PhoneInputVariant = InputVariant;

export interface Country {
  /** Display name, e.g. "India". */
  name: string;

  /** ISO2 code, e.g. "in". */
  code: string;

  /** International dialing code, e.g. "+91". */
  isd: string;
}

export interface PhoneProps extends InputLabelingProps {
  /** Visual size of the control. */
  size?: InputSize;

  /** Style variant of the control. */
  variant?: PhoneInputVariant;

  /** Placeholder text for the number input. */
  placeholder?: string;

  /** Disables the country picker and the number input. */
  disabled?: boolean;
}

export interface PhoneEmits {
  /** The edited value, once: on Enter, on leaving the control, or on picking a country for a number. */
  change: [value: string];
}

export interface PhoneSlots {
  /** Overrides the rendered label content. Receives `{ required }`. */
  label?: (props: { required: boolean }) => any;

  /** Overrides the rendered description content. */
  description?: () => any;

  /** Content rendered at the end of the control shell. */
  suffix?: () => any;
}

