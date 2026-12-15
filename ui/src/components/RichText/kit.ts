/** The rich-text editor setup of the Text Editor field. */
import { ref } from "vue";
import type { MaybeRefOrGetter } from "vue";
import { Extension } from "@tiptap/core";
import {
  RichTextKit,
  Paragraph,
  H2,
  H3,
  H4,
  Separator,
  Bold,
  Italic,
  FontColor,
  AlignLeft,
  AlignCenter,
  AlignRight,
  BulletList,
  OrderedList,
  InsertImage,
  InsertVideo,
  InsertLink,
  Blockquote,
  InlineCode,
  HorizontalRule,
  InsertTable,
} from "frappe-ui/editor";
import type { MentionSuggestionItem, UploadFunction } from "frappe-ui/editor";

/** The kit with no iframe. With no `mentions`, stored mentions draw but `@` opens no menu. An
 * `uploadAttachment` replaces the editor's upload for attachments only. */
export function richTextKit(
  mentions?: MaybeRefOrGetter<MentionSuggestionItem[]>,
  uploadAttachment?: UploadFunction
) {
  return RichTextKit.configure({
    attachment: uploadAttachment ? { uploadFunction: uploadAttachment } : {},
    // H1 stays parseable, so a desk v1 value keeps its headings; the toolbar offers none.
    heading: { levels: [1, 2, 3, 4, 5, 6] },
    mention: mentions ? { items: mentions } : {},
    // Server sanitizing drops iframes, so a pasted URL would become an embed lost on save.
    iframe: false,
  });
}

/** A toolbar key bumped once the view mounts: frappe-ui reads disabled states before the view
 * exists and then only on a transaction. Do not dispatch one instead: it rewrites stored HTML. */
export function useToolbarKey() {
  const key = ref(0);
  const extension = Extension.create({
    name: "toolbarKey",
    onCreate() {
      key.value++;
    },
  });
  return { key, extension };
}

export const richTextToolbar = [
  {
    ...Paragraph,
    // `setParagraph` cannot run in a paragraph, where the button is pressed.
    isDisabled: (editor) => !editor.isActive("paragraph") && Paragraph.isDisabled?.(editor) === true,
  } satisfies typeof Paragraph,
  H2,
  H3,
  H4,
  Separator,
  Bold,
  Italic,
  FontColor,
  Separator,
  AlignLeft,
  AlignCenter,
  AlignRight,
  BulletList,
  OrderedList,
  Separator,
  InsertImage,
  InsertVideo,
  InsertLink,
  Blockquote,
  InlineCode,
  HorizontalRule,
  InsertTable,
];

/** The bar over a selection in a panel row: no headings, so it fits inside the row's box. */
export const richTextBubble = [Bold, Italic, InsertLink, InlineCode, BulletList, OrderedList];
