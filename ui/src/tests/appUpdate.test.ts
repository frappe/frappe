import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { requestMock, toastMock } = vi.hoisted(() => ({
  requestMock: vi.fn(),
  toastMock: vi.fn(),
}));

vi.mock("frappe-ui", () => ({ frappeRequest: requestMock, toast: toastMock }));

import { BUILD_VERSION_METHOD, watchForAppUpdate } from "../appUpdate";
import type { AppUpdateOptions } from "../appUpdate";

type Handler = (...args: unknown[]) => void;

function fakeSocket() {
  const handlers = new Map<string, Set<Handler>>();
  const fire = (event: string) => handlers.get(event)?.forEach((handler) => handler());
  return {
    emit: () => {},
    on: (event: string, handler: Handler) => {
      handlers.set(event, (handlers.get(event) ?? new Set()).add(handler));
    },
    off: (event: string, handler: Handler) => {
      handlers.get(event)?.delete(handler);
    },
    fire,
    reconnect() {
      fire("disconnect");
      fire("connect");
    },
    listeners: () => [...handlers.values()].reduce((count, set) => count + set.size, 0),
  };
}

const flush = () => new Promise((resolve) => setTimeout(resolve));
const failToLoadChunk = () => window.dispatchEvent(new Event("vite:preloadError"));

describe("watchForAppUpdate", () => {
  let socket: ReturnType<typeof fakeSocket>;
  let stop: () => void = () => {};

  function watch(options: AppUpdateOptions = {}) {
    stop = watchForAppUpdate(socket, { title: "CRM has been updated", bootVersion: "1.0", ...options });
  }

  beforeEach(() => {
    vi.stubEnv("DEV", false);
    requestMock.mockReset();
    toastMock.mockReset();
    socket = fakeSocket();
  });

  afterEach(() => {
    stop();
    vi.unstubAllEnvs();
  });

  it("asks to reload when the site is updated", () => {
    watch();
    socket.fire("version-update");

    expect(toastMock).toHaveBeenCalledExactlyOnceWith(
      "CRM has been updated",
      expect.objectContaining({
        description: "Reload to get the latest version.",
        duration: Infinity,
        action: expect.objectContaining({ label: "Reload" }),
      }),
    );
  });

  it("has a title of its own", () => {
    watch({ title: undefined });
    socket.fire("version-update");

    expect(toastMock.mock.calls[0][0]).toBe("The app has been updated");
  });

  it("reuses one toast for every trigger", async () => {
    requestMock.mockResolvedValue("2.0");
    watch();
    socket.fire("version-update");
    socket.reconnect();
    failToLoadChunk();
    await flush();

    const ids = toastMock.mock.calls.map(([, options]) => options.id);
    expect(ids).toHaveLength(3);
    expect(ids[0]).toBeTruthy();
    expect(new Set(ids).size).toBe(1);
  });

  it("reloads the page from the toast", () => {
    const reload = vi.spyOn(window.location, "reload").mockImplementation(() => {});
    watch();
    socket.fire("version-update");
    toastMock.mock.calls[0][1].action.onClick();

    expect(reload).toHaveBeenCalledOnce();
    reload.mockRestore();
  });

  it("asks to reload when the build changed while the socket was away", async () => {
    requestMock.mockResolvedValue("2.0");
    watch();
    socket.reconnect();
    await flush();

    expect(requestMock).toHaveBeenCalledExactlyOnceWith({
      url: BUILD_VERSION_METHOD,
      method: "GET",
    });
    expect(toastMock).toHaveBeenCalledOnce();
  });

  it("asks once for each new build", async () => {
    watch();
    for (const version of ["2.0", "2.0", "3.0"]) {
      requestMock.mockResolvedValue(version);
      socket.reconnect();
      await flush();
    }

    expect(toastMock).toHaveBeenCalledTimes(2);
  });

  it("asks once when two reconnects wait for the same build", async () => {
    requestMock.mockResolvedValue("2.0");
    watch();
    socket.reconnect();
    socket.reconnect();
    await flush();

    expect(requestMock).toHaveBeenCalledTimes(2);
    expect(toastMock).toHaveBeenCalledOnce();
  });

  it.each([
    ["the same", "1.0"],
    ["unknown", null],
    ["empty", ""],
  ])("stays quiet when the server's build is %s", async (_, version) => {
    requestMock.mockResolvedValue(version);
    watch();
    socket.reconnect();
    await flush();

    expect(requestMock).toHaveBeenCalledOnce();
    expect(toastMock).not.toHaveBeenCalled();
  });

  it("stays quiet when the version request fails", async () => {
    requestMock.mockRejectedValue(new Error("502"));
    watch();
    socket.reconnect();
    await flush();

    expect(toastMock).not.toHaveBeenCalled();
  });

  it("does not ask the server without a boot version", async () => {
    watch({ bootVersion: "" });
    socket.reconnect();
    failToLoadChunk();
    await flush();

    expect(requestMock).not.toHaveBeenCalled();
  });

  it("does not ask the server on the first connect", async () => {
    watch();
    socket.fire("connect");
    await flush();

    expect(requestMock).not.toHaveBeenCalled();
  });

  it("asks the server when the first connect needed another try", async () => {
    requestMock.mockResolvedValue("2.0");
    watch();
    socket.fire("connect_error");
    socket.fire("connect");
    await flush();

    expect(toastMock).toHaveBeenCalledOnce();
  });

  it("takes the app's own way to read the version", async () => {
    const fetchVersion = vi.fn().mockResolvedValue("2.0");
    watch({ fetchVersion });
    socket.reconnect();
    await flush();

    expect(fetchVersion).toHaveBeenCalledOnce();
    expect(requestMock).not.toHaveBeenCalled();
    expect(toastMock).toHaveBeenCalledOnce();
  });

  it("asks to reload each time an import fails after an update", async () => {
    requestMock.mockResolvedValue("2.0");
    watch();
    failToLoadChunk();
    await flush();
    failToLoadChunk();
    await flush();

    expect(toastMock).toHaveBeenCalledTimes(2);
  });

  it.each([
    ["the same", "1.0"],
    ["unknown", null],
  ])("stays quiet when an import fails and the server's build is %s", async (_, version) => {
    requestMock.mockResolvedValue(version);
    watch();
    failToLoadChunk();
    await flush();

    expect(requestMock).toHaveBeenCalledOnce();
    expect(toastMock).not.toHaveBeenCalled();
  });

  it("still catches a missing chunk without a socket", async () => {
    requestMock.mockResolvedValue("2.0");
    stop = watchForAppUpdate(undefined, { bootVersion: "1.0" });
    failToLoadChunk();
    await flush();

    expect(toastMock).toHaveBeenCalledOnce();
  });

  it("does nothing on the dev server", async () => {
    vi.stubEnv("DEV", true);
    watch();
    failToLoadChunk();
    await flush();

    expect(socket.listeners()).toBe(0);
    expect(requestMock).not.toHaveBeenCalled();
    expect(toastMock).not.toHaveBeenCalled();
  });

  it("removes every listener when stopped", async () => {
    watch();
    expect(socket.listeners()).toBe(4);
    stop();
    failToLoadChunk();
    await flush();

    expect(socket.listeners()).toBe(0);
    expect(requestMock).not.toHaveBeenCalled();
    expect(toastMock).not.toHaveBeenCalled();
  });

  it("drops an answer that arrives after it is stopped", async () => {
    requestMock.mockResolvedValue("2.0");
    watch();
    socket.reconnect();
    stop();
    await flush();

    expect(toastMock).not.toHaveBeenCalled();
  });
});
