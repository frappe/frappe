import { ref, watch } from "vue";
import type { EmailComposerHostOptions } from "./hostOptions";

const TIMEOUT = 10_000;

/**
 * The recipients the host's `unsubscribed` hook says opted out of the record's emails, read again
 * as the recipients change. `checking` is true while a read is on its way, up to 10 seconds.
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
      const found = await readInTime(() => hook(doctype, name, emails));
      if (stale) return;
      unsubscribed.value = found;
      checking.value = false;
    },
    { immediate: true }
  );

  return { unsubscribed, checking };
}

// The server drops unsubscribed recipients itself, so a failed, late or malformed answer lets the
// email go.
function readInTime(
  read: () => Promise<string[]> | string[]
): Promise<string[]> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const late = new Promise<never>((_, reject) => {
    timer = setTimeout(reject, TIMEOUT);
  });
  return Promise.race([Promise.resolve().then(read), late])
    .then(
      (answer) => (Array.isArray(answer) ? answer : []),
      () => []
    )
    .finally(() => clearTimeout(timer));
}
