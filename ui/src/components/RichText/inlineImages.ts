/** Images added before a record's first save stay in its HTML as data URLs. On save, frappe's
 * `extract_images_from_doc` turns each one into a private File attached to the record. */
import { Extension } from "@tiptap/core";
import { Plugin, type EditorState } from "@tiptap/pm/state";
import { getConfig } from "frappe-ui";
import type { UploadedMedia } from "frappe-ui/editor";
import { formatBytes } from "../FileUpload/useUploader";
import { translate as __ } from "../../utils/translate";

// frappe's limit when a site sets none.
const DEFAULT_MAX_FILE_SIZE = 25 * 1024 * 1024;

// The editor takes only an http(s) URL from an upload, so an image goes in under a relative
// marker, which the plugin swaps for the data URL in the same dispatch: no view or HTML sees it.
const MARKER = "#inline-image-";

export function useInlineImages() {
  const staged = new Map<string, string>();
  let count = 0;

  async function stage(file: File): Promise<UploadedMedia> {
    const limit = Number(getConfig("maxFileSize")) || DEFAULT_MAX_FILE_SIZE;
    if (file.size > limit) {
      throw new Error(
        __("This image is {0}; the limit is {1}.", [formatBytes(file.size), formatBytes(limit)])
      );
    }
    const marker = `${MARKER}${++count}`;
    staged.set(marker, await toDataUrl(file));
    return { file_url: marker, file_name: file.name, file_type: file.type, file_size: file.size };
  }

  const extension = Extension.create({
    name: "inlineImages",
    addProseMirrorPlugins() {
      const appendTransaction = (_trs: unknown, _old: unknown, state: EditorState) =>
        swapMarkers(state, staged);
      return [new Plugin({ appendTransaction })];
    },
  });

  return { stage, extension };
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
// parse, so they go.
function toDataUrl(file: File): Promise<string> {
  const name = file.name.replace(/[^\w.-]+/g, "-");
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const url = reader.result as string;
      resolve(name ? url.replace(";base64,", `;filename=${name};base64,`) : url);
    };
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}
