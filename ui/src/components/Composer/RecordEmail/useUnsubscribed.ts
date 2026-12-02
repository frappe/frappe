import { ref, watch } from "vue";
import type { EmailComposerHostOptions } from "./hostOptions";

/**
 * The recipients the host's `unsubscribed` hook says opted out of the record's emails, read again
 * as the recipients change. `checking` is true while a read is on its way.
 */
export function useUnsubscribed(
  doctype: string,
  name: string,
  recipients: () => string[],
  hook: EmailComposerHostOptions["unsubscribed"]
) {
  const unsubscribed = ref<string[]>([]);
  const checking = ref(false);

  watch(
    recipients,
    async (emails, _, onCleanup) => {
      let stale = false;
      onCleanup(() => (stale = true));
      if (!hook || !emails.length) {
        unsubscribed.value = [];
        checking.value = false;
        return;
      }
      checking.value = true;
      // The server drops unsubscribed recipients itself, so a failed read lets the email go.
      const found = await Promise.resolve()
        .then(() => hook(doctype, name, emails))
        .catch(() => []);
      if (stale) return;
      unsubscribed.value = found;
      checking.value = false;
    },
    { immediate: true }
  );

  return { unsubscribed, checking };
}
