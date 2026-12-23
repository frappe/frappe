import { frappeRequest, toast } from "frappe-ui";
import type { RealtimeSocket } from "./socket";
import { translate as __ } from "./utils/translate";

export const BUILD_VERSION_METHOD = "frappe.sessions.get_current_build_version";

const TOAST_ID = "app-update";

type BuildVersion = string | null | undefined;

export interface AppUpdateOptions {
  /** The toast's title, translated, such as "CRM has been updated". */
  title?: string;
  /** The `build_version` the page booted with. Without it, a reconnect checks nothing. */
  bootVersion?: BuildVersion;
  /** Reads the build version the server has now. Defaults to Frappe's own endpoint. */
  fetchVersion?: () => Promise<BuildVersion>;
}

/**
 * Asks the user to reload once the site is updated under an open page. Call it once, where the
 * app connects its socket. Returns a function that stops watching.
 *
 * Does nothing on the Vite dev server, which updates the page itself.
 */
export function watchForAppUpdate(
  socket: RealtimeSocket | undefined,
  { title, bootVersion, fetchVersion = fetchBuildVersion }: AppUpdateOptions = {},
): () => void {
  if (import.meta.env?.DEV) return () => {};

  let knownVersion = bootVersion;
  let wasOffline = false;
  let stopped = false;

  const askToReload = () => showReloadToast(title);

  const onOffline = () => {
    wasOffline = true;
  };

  // `version-update` is sent once, while the bench restarts, so a page that was offline then
  // never gets it.
  const onConnect = async () => {
    if (!wasOffline) return;
    wasOffline = false;
    if (!knownVersion) return;

    const version = await fetchVersion().catch(() => null);
    if (stopped || !version || version === knownVersion) return;
    // Once per build: a toast the user closed stays closed on the next reconnect.
    knownVersion = version;
    askToReload();
  };

  socket?.on("version-update", askToReload);
  socket?.on("disconnect", onOffline);
  socket?.on("connect_error", onOffline);
  socket?.on("connect", onConnect);
  // The update deleted the chunk this page asked for.
  window.addEventListener("vite:preloadError", askToReload);

  return () => {
    stopped = true;
    socket?.off("version-update", askToReload);
    socket?.off("disconnect", onOffline);
    socket?.off("connect_error", onOffline);
    socket?.off("connect", onConnect);
    window.removeEventListener("vite:preloadError", askToReload);
  };
}

function fetchBuildVersion(): Promise<BuildVersion> {
  return frappeRequest<BuildVersion>({ url: BUILD_VERSION_METHOD, method: "GET" });
}

function showReloadToast(title?: string) {
  toast(title || __("The app has been updated"), {
    id: TOAST_ID,
    description: __("Reload to get the latest version."),
    duration: Infinity,
    action: { label: __("Reload"), onClick: () => window.location.reload() },
  });
}
