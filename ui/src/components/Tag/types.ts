export interface TagRecord {
  name: string;
  color?: string | null;
}

/** One entry of `update_document_tags`'s `added`; `color` only applies to a new Tag. */
export interface AddedTag {
  name: string;
  color?: string;
}

export interface TagProps {
  label: string;
  color?: string | null;
}

export interface TagPickerProps {
  doctype: string;
  docname: string;
  /** App whose tags the picker lists; tags added here join this app. */
  app: string;
  /** The document's `_user_tags`. Left out, the picker loads it itself. */
  tags?: string;
  disabled?: boolean;
}

export interface TagPickerEmits {
  /** The document's tags after a saved batch. */
  change: [tags: string[]];
}
