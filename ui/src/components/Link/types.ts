import type { InputLabelingProps as AtomLabelingProps } from "frappe-ui";
import { InputLabelingProps } from "../types";

export interface LinkProps extends Omit<InputLabelingProps, "error"> {
  error?: AtomLabelingProps["error"];
  doctype: string;
  filters?: Record<string, unknown>;
  /** Splits the list into labelled sections, in this order; without it the list is flat. */
  groups?: LinkGroup[];
  /** A whitelisted link query to search with instead of the doctype's own search. */
  query?: string;
  creatable?: boolean;
  /** The current record's address; with one, the field shows an arrow to it whose plain click emits `redirect`. */
  href?: string | null;
  /** @deprecated Pass `href`. Kept for Studio apps; with no address the arrow's click emits `redirect`. */
  redirectable?: boolean;
  editable?: boolean;
  disabled?: boolean;
  placeholder?: string;
  /** What the current value displays as until the search returns it. */
  title?: string;
  /** Label options by ID, not title; disables client-side filtering. */
  idLabels?: boolean;
  /** Drawn in a panel row: ghost, no label, description or error text, the full column wide. */
  panel?: boolean;
  /** Listed above the search's options while their label holds the typed text; a value among them shows its label and reads no title. */
  extraOptions?: LinkOption[];
}

export interface LinkSlots {
  /** Content rendered in the input's suffix region. Scoped. */
  suffix?: (props: Record<string, unknown>) => any;
  /** Custom render for the "Create New" option, always the last row; receives the typed query. */
  "item-create"?: (props: { query: string }) => any;
}

export type LinkEmits = {
  create: [query: string];
  /** A plain click on the arrow; a modified click is left to the browser. */
  redirect: [value: string];
  edit: [value: string];
};

export interface LinkExposed {
  reload: () => void;
  /** `fresh` asks past any cached answer, as after a record is created. */
  search: (text: string, options?: { fresh?: boolean }) => void;
  focus: () => void;
}

/** One section of a Link's list. A record shows in the first section that matches it. */
export interface LinkGroup {
  label: string;
  /** Records matching these, on top of the field's own filters. Leave out for "everything else". */
  filters?: Record<string, unknown>;
}

export type LinkOption = {
  label: string;
  value: string;
  description?: string;
};
