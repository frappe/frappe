/** Images added before a record's first save stay in its HTML as data URLs. On save, frappe's
 * `extract_images_from_doc` turns each one into a private File attached to the record. */
import { Extension, type Editor } from "@tiptap/core";
import { Plugin, type EditorState } from "@tiptap/pm/state";
import { getConfig } from "frappe-ui";
import type { UploadedMedia } from "frappe-ui/editor";
import { formatBytes } from "../FileUpload/useUploader";
import { translate as __ } from "../../utils/translate";

// frappe's limit for a file, and for a request body, when a site sets none. The save sends every
// data URL in one request, so the images in a field share it.
const DEFAULT_MAX_FILE_SIZE = 25 * 1024 * 1024;

// The editor takes only an http(s) URL from an upload, so an image goes in under a relative
// marker, which the plugin swaps for the data URL in the same dispatch: no view or HTML sees it.
const MARKER = "#inline-image-";

export function useInlineImages() {
  const staged = new Map<string, string>();
  let count = 0;
  let editor: Editor | null = null;

  async function stage(file: File): Promise<UploadedMedia> {
    checkSize(file, editor ? inlineLength(editor.state) : 0);
    const marker = `${MARKER}${++count}`;
    staged.set(marker, await toDataUrl(file));
    return { file_url: marker, file_name: file.name, file_type: file.type, file_size: file.size };
  }

  const extension = Extension.create({
    name: "inlineImages",
    // Ahead of frappe-ui's media plugin, so its size probe reads the data URL, not the marker.
    priority: 1000,
    onCreate() {
      editor = this.editor;
    },
    addProseMirrorPlugins() {
      const appendTransaction = (_trs: unknown, _old: unknown, state: EditorState) =>
        swapMarkers(state, staged);
      return [new Plugin({ appendTransaction })];
    },
  });

  return { stage, extension };
}

function checkSize(file: File, inline: number) {
  const limit = Math.min(Number(getConfig("maxFileSize")) || Infinity, DEFAULT_MAX_FILE_SIZE);
  if (!file.size) throw new Error(__("This image is empty."));
  if (file.size > limit) {
    const sizes = [formatBytes(file.size), formatBytes(limit)];
    throw new Error(__("This image is {0}; the limit is {1}.", sizes));
  }
  // base64 takes 4 characters for every 3 bytes.
  if (inline + Math.ceil(file.size / 3) * 4 > limit) {
    throw new Error(
      __("Images added before the first save can take {0} in all. Save, then add this one.", [
        formatBytes(limit),
      ])
    );
  }
}

function inlineLength(state: EditorState) {
  let length = 0;
  state.doc.descendants((node) => {
    const src = node.type.name === "image" ? node.attrs.src : null;
    if (typeof src === "string" && src.startsWith("data:")) length += src.length;
  });
  return length;
}

function swapMarkers(state: EditorState, staged: Map<string, string>) {
  if (!staged.size) return null;
  const tr = state.tr;
  state.doc.descendants((node, pos) => {
    const dataUrl = staged.get(node.attrs.src);
    if (node.type.name !== "image" || !dataUrl) return;
    tr.setNodeMarkup(pos, undefined, { ...node.attrs, src: dataUrl });
    staged.delete(node.attrs.src);
  });
  return tr.docChanged ? tr : null;
}

// The name rides in the URL, so the File keeps it. `;`, `,` or a quote would break the server's
// parse, so they go. With no extension, the server names the File from its type instead.
function toDataUrl(file: File): Promise<string> {
  const name = file.name.replace(/[^\p{L}\p{N}_.-]+/gu, "-");
  const header = /\.\w+$/.test(name) ? `;filename=${name};base64,` : ";base64,";
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve((reader.result as string).replace(";base64,", header));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}
