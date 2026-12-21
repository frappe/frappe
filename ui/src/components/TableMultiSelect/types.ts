import type { InputLabelingProps as AtomLabelingProps } from "frappe-ui";

interface InputLabelingProps {
  label?: string;
  description?: string;
  error?: AtomLabelingProps["error"];
  required?: boolean;
}

export interface TableMultiSelectProps extends InputLabelingProps {
  /** Doctype the links point at — the picker searches its records. */
  doctype: string;
  /** Link search filters, forwarded to the search. */
  filters?: Record<string, unknown>;
  placeholder?: string;
  disabled?: boolean;
  /** Drawn in a panel row: the trigger has no fill or border, since the row's box draws them. */
  panel?: boolean;
  /** Show a Create action in the footer; it emits `create` and closes, and the host creates. */
  creatable?: boolean;
  /** What selected values display as until the search returns them. */
  titles?: Record<string, string>;
}

export type TableMultiSelectEmits = {
  /** Fired when the footer "Create" action is clicked, with the typed query. */
  create: [query: string];
};

export interface TableMultiSelectSlots {
  /** The footer Create action's label; receives the typed query. */
  create?: (props: { query: string }) => any;
  /** Replaces the description text. */
  description?: () => any;
}

export interface TableMultiSelectExposed {
  /** `fresh` asks past any cached answer, as after a record is created. */
  search: (text: string, options?: { fresh?: boolean }) => void;
  focus: () => void;
}

export type TableMultiSelectOption = {
  label: string;
  value: string;
};
