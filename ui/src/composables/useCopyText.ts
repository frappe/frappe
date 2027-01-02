import { useClipboard } from "@vueuse/core";
import { toast } from "frappe-ui";
import { translate as __ } from "../utils/translate";

/** Copies text and says so in a toast. */
export function useCopyText() {
  /** `legacy` copies on http sites too, where the browser has no Clipboard API. */
  const { copy } = useClipboard({ legacy: true });

  return async function copyText(text: string, done: string) {
    try {
      await copy(text);
      toast.success(done);
    } catch {
      toast.error(__("Couldn't copy. Select the text and copy it yourself."));
    }
  };
}
