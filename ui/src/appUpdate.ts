import { frappeRequest, toast } from "frappe-ui";
import type { RealtimeSocket } from "./socket";
import { translate as __ } from "./utils/translate";

export const BUILD_VERSION_METHOD = "frappe.sessions.get_current_build_version";

const TOAST_ID = "app-update";

type BuildVersion = string | null | undefined;

export interface AppUpdateOptions {
  /** The toast's title, translated, such as "CRM has been updated". */
  title?: string;
  /** The `build_version` the page booted with. Without it, only `version-update` shows the toast. */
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

  // Reads the old version again after the request: another check can change it meanwhile.
  const checkVersion = async (getOldVersion: () => BuildVersion) => {
    if (!getOldVersion()) return;
    const version = await fetchVersion().catch(() => null);
    if (stopped || !version || version === getOldVersion()) return;
    knownVersion = version;
    askToReload();
  };

  const onOffline = () => {
    wasOffline = true;
  };

  // `version-update` is sent once, while the bench restarts, so a page that was offline then
  // never gets it.
  const onConnect = () => {
    if (!wasOffline) return;
    wasOffline = false;
    // Once per build: a toast the user closed stays closed on the next reconnect.
    checkVersion(() => knownVersion);
  };

  // Vite also sends this when an ad blocker or another server fails an import, so it is no
  // proof of an update.
  const onPreloadError = () => checkVersion(() => bootVersion);

  socket?.on("version-update", askToReload);
  socket?.on("disconnect", onOffline);
  socket?.on("connect_error", onOffline);
  socket?.on("connect", onConnect);
  window.addEventListener("vite:preloadError", onPreloadError);

  return () => {
    stopped = true;
    socket?.off("version-update", askToReload);
    socket?.off("disconnect", onOffline);
    socket?.off("connect_error", onOffline);
    socket?.off("connect", onConnect);
    window.removeEventListener("vite:preloadError", onPreloadError);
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
