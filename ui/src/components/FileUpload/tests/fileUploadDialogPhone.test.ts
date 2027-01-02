// @vitest-environment happy-dom
// On a phone the upload dialog opens as a BottomSheet, as every phone dialog in the kit.
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, ref, type App } from "vue";

const phone = ref(true);
vi.mock("../../../composables/usePhone", () => ({ usePhone: () => phone }));

import FileUploadDialog from "../FileUploadDialog.vue";

let app: App | undefined;

afterEach(() => {
  app?.unmount();
  app = undefined;
  document.body.innerHTML = "";
});

async function render() {
  const host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({
    render: () =>
      h(FileUploadDialog, { open: true, multiple: true, title: "Attach files" }),
  });
  app.mount(host);
  for (let i = 0; i < 5; i++) await nextTick();
  await new Promise((resolve) => setTimeout(resolve, 0));
}

describe("FileUploadDialog", () => {
  it("opens as a titled bottom sheet on a phone, with no drop hint", async () => {
    phone.value = true;
    await render();

    const sheet = document.body.querySelector('[data-slot="content"]')!;
    expect(sheet).not.toBeNull();
    expect(sheet.textContent).toContain("Attach files");
    expect(sheet.textContent).toContain("Upload from device");
    expect(sheet.textContent).not.toContain("or drop files");
  });

  it("stays a bare dialog with the drop hint on a computer", async () => {
    phone.value = false;
    await render();

    expect(document.body.textContent).toContain("Upload from device");
    expect(document.body.textContent).toContain("or drop files");
    expect(document.body.textContent).not.toContain("Attach files");
  });
});
