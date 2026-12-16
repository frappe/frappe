// A chip shows only a name, so clicking it copies the address behind it.
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { createApp, h, nextTick, type App } from "vue";
import { toast } from "frappe-ui";

const copy = vi.hoisted(() => vi.fn());
vi.mock("@vueuse/core", async (original) => ({
  ...(await original<typeof import("@vueuse/core")>()),
  useClipboard: () => ({ copy }),
}));

import RecipientSelect from "../RecipientSelect.vue";

const recipient = { email: "jane@example.com", label: "Jane Doe" };
const onUpdate = vi.fn();
let app: App;
let chip: HTMLElement;

beforeEach(async () => {
  copy.mockReset().mockResolvedValue(undefined);
  onUpdate.mockReset();
  vi.spyOn(toast, "success").mockReturnValue("");
  vi.spyOn(toast, "error").mockReturnValue("");
  const host = document.body.appendChild(document.createElement("div"));
  app = createApp({
    render: () =>
      h(RecipientSelect, {
        modelValue: [recipient],
        "onUpdate:modelValue": onUpdate,
      }),
  });
  app.mount(host);
  await nextTick();
  chip = host.querySelector<HTMLElement>('[data-slot="tag"] [role="button"]')!;
});

afterEach(() => {
  app.unmount();
  document.body.innerHTML = "";
  vi.restoreAllMocks();
});

it("copies the address, not the name, on click", async () => {
  chip.click();
  await vi.waitFor(() =>
<<<<<<< HEAD
    expect(toast.success).toHaveBeenCalledWith("Copied to clipboard.")
=======
    expect(toast.success).toHaveBeenCalledWith("jane@example.com copied")
>>>>>>> e7f49cb (feat(ui): copy a recipient's email by clicking its chip)
  );
  expect(copy).toHaveBeenCalledWith("jane@example.com");
  expect(onUpdate).not.toHaveBeenCalled();
});

it("copies on Enter", () => {
  chip.dispatchEvent(
    new KeyboardEvent("keydown", { key: "Enter", bubbles: true })
  );
  expect(copy).toHaveBeenCalledWith("jane@example.com");
});

it("says so when copying fails", async () => {
  copy.mockRejectedValue(new Error("denied"));
  chip.click();
  await vi.waitFor(() => expect(toast.error).toHaveBeenCalled());
  expect(toast.success).not.toHaveBeenCalled();
});

it("removes without copying", () => {
  document
    .querySelector<HTMLElement>('[aria-label="Remove recipient"]')!
    .click();
  expect(onUpdate).toHaveBeenCalledWith([]);
  expect(copy).not.toHaveBeenCalled();
});
