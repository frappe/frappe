// An Attachment Gallery shows the record's files from `get_filtered_attachments`, sorted by name:
// images as pictures that open the viewer, other files as links. Add and Delete only when editable.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, ref } from "vue";
import type { App } from "vue";
import { toast } from "frappe-ui";
import AttachmentGalleryField from "../AttachmentGalleryField.vue";
import { DocKey } from "../types";
import type { FieldMeta } from "../types";

const network = vi.hoisted(() => ({
  rows: [] as Record<string, unknown>[],
  resources: [] as Record<string, any>[],
  instances: [] as Record<string, any>[],
  call: vi.fn(async () => undefined),
  /** Resources another gallery already made, by JSON cache key. */
  cached: {} as Record<string, Record<string, any>>,
}));

const phone = ref(false);
vi.mock("../../../composables/usePhone", () => ({ usePhone: () => phone }));

vi.mock("frappe-ui", async (importOriginal) => {
  const actual = await importOriginal<typeof import("frappe-ui")>();
  const { reactive } = await import("vue");
  return {
    ...actual,
    call: network.call,
    getCachedResource: (key: unknown) => network.cached[JSON.stringify(key)] ?? null,
    createResource: (options: Record<string, any>) => {
      network.resources.push(options);
      const resource: Record<string, any> = reactive({
        data: null,
        error: null,
        reload: vi.fn(
          async () => (resource.data = network.rows.map((row) => ({ ...row }))),
        ),
      });
      network.instances.push(resource);
      resource.reload();
      return resource;
    },
  };
});

const FILES = [
  {
    name: "F2",
    file_name: "site-front.jpg",
    file_url: "/files/site-front.jpg",
  },
  {
    name: "F3",
    file_name: "quote.pdf",
    file_url: "/private/files/quote.pdf",
    is_private: 1,
  },
  { name: "F1", file_name: "site-back.png", file_url: "/files/site-back.png" },
];

let app: App | undefined;
let host: HTMLElement | undefined;

beforeEach(() => {
  phone.value = false;
  network.rows = FILES;
  network.resources = [];
  network.instances = [];
  network.call.mockClear();
  network.cached = {};
});

afterEach(() => {
  app?.unmount();
  host?.remove();
  document.body.innerHTML = "";
  app = undefined;
  host = undefined;
});

function mount(
  options: {
    field?: Partial<FieldMeta>;
    doc?: Record<string, any>;
    panel?: boolean;
  } = {},
) {
  const doc = ref({
    doctype: "Project",
    name: "PRJ-1",
    modified: "1",
    ...options.doc,
  });
  host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({
    render: () =>
      h(AttachmentGalleryField, {
        field: {
          fieldname: "photos",
          fieldtype: "Attachment Gallery",
          label: "Site photos",
          ...options.field,
        },
        modelValue: null,
        panel: options.panel,
      }),
  });
  app.provide(DocKey, doc);
  app.mount(host);
  return { root: host, doc };
}

async function settle() {
  for (let i = 0; i < 5; i++) {
    await vi.dynamicImportSettled();
    await nextTick();
  }
}

const text = (element: Element) =>
  element.textContent!.replace(/\s+/g, " ").trim();
const tiles = (root: Element) => [...root.querySelectorAll("[data-slot=tile]")];

describe("Attachment Gallery", () => {
  it("keeps Delete on a phone's file tiles, which have no hover and no viewer", async () => {
    phone.value = true;
    const { root } = mount();
    await settle();
    const deletable = tiles(root).map((tile) => !!tile.querySelector("[data-slot=delete]"));
    // Sorted: quote.pdf, site-back.png, site-front.jpg.
    expect(deletable).toEqual([true, false, false]);
    expect(root.querySelector("[data-slot=delete]")!.className).not.toContain("opacity-0");
  });

  it("asks to save an unsaved record and fetches nothing", () => {
    const { root } = mount({ doc: { __islocal: 1, name: "new-project-1" } });
    expect(text(root.querySelector("[data-slot=message]")!)).toBe(
      "Save the record to attach files.",
    );
    expect(network.resources).toHaveLength(0);
  });

  it("shares the request another gallery of the record has in flight", () => {
    const key = ["frappe.desk.form.load.get_filtered_attachments", "Project", "PRJ-1", "photos", []];
    const inFlight = { data: null, error: null, loading: true, reload: vi.fn() };
    network.cached[JSON.stringify(key)] = inFlight;
    mount();
    expect(network.resources).toHaveLength(0);
    expect(inFlight.reload).not.toHaveBeenCalled();
  });

  it("loads the record's files from get_filtered_attachments with GET", () => {
    mount();
    expect(network.resources).toHaveLength(1);
    const [resource] = network.resources;
    expect(resource.url).toBe("frappe.desk.form.load.get_filtered_attachments");
    expect(resource.method).toBe("GET");
    expect(resource.params).toEqual({
      dt: "Project",
      dn: "PRJ-1",
      filters: "[]",
    });
    expect(resource.cache).toEqual([
      "frappe.desk.form.load.get_filtered_attachments",
      "Project",
      "PRJ-1",
      "photos",
      [],
    ]);
  });

  it("passes the field's link filters as JSON File rows, eval: values read from the record", () => {
    mount({
      field: {
        linkFilters: JSON.stringify([
          ["File", "attached_to_field", "=", "photos"],
          ["File", "file_type", "=", "eval:doc.kind"],
        ]),
      },
      doc: { kind: "PNG" },
    });
    expect(JSON.parse(network.resources[0].params.filters)).toEqual([
      ["File", "attached_to_field", "=", "photos"],
      ["File", "file_type", "=", "PNG"],
    ]);
  });

  it("takes the filters FormLayout already resolved over the raw link filters", () => {
    mount({
      field: {
        filters: { attached_to_field: ["=", "photos"] },
        linkFilters: JSON.stringify([
          ["File", "attached_to_field", "=", "other"],
        ]),
      },
    });
    expect(JSON.parse(network.resources[0].params.filters)).toEqual([
      ["File", "attached_to_field", "=", "photos"],
    ]);
  });

  it("sorts the tiles by file name", async () => {
    const { root } = mount();
    await settle();
    expect(
      tiles(root).map((tile) =>
        tile.querySelector("[title]")!.getAttribute("title"),
      ),
    ).toEqual(["quote.pdf", "site-back.png", "site-front.jpg"]);
  });

  it("draws an image as a lazy picture and any other file as a link to a new tab", async () => {
    const { root } = mount();
    await settle();
    const [pdf, png] = tiles(root);
    const image = png.querySelector("[data-slot=image] img")!;
    expect(image.getAttribute("src")).toBe("/files/site-back.png");
    expect(image.getAttribute("alt")).toBe("site-back.png");
    expect(image.getAttribute("loading")).toBe("lazy");
    const link = pdf.querySelector("a[data-slot=file]")!;
    expect(link.getAttribute("href")).toBe("/private/files/quote.pdf");
    expect(link.getAttribute("target")).toBe("_blank");
    expect(text(link)).toBe("quote.pdf");
    expect(pdf.querySelector("img")).toBeNull();
  });

  it("offers Add and Delete when editable", async () => {
    const { root } = mount();
    await settle();
    expect(root.querySelector("[data-slot=add]")).not.toBeNull();
    expect(root.querySelectorAll("[data-slot=delete]")).toHaveLength(3);
  });

  it("has no Add tile and no Delete when read-only", async () => {
    const { root } = mount({ field: { readOnly: true } });
    await settle();
    expect(tiles(root)).toHaveLength(3);
    expect(root.querySelector("[data-slot=add]")).toBeNull();
    expect(root.querySelector("[data-slot=delete]")).toBeNull();
  });

  it('reads "No attachments" when read-only and empty', async () => {
    network.rows = [];
    const { root } = mount({ field: { readOnly: true } });
    await settle();
    expect(text(root.querySelector("[data-slot=message]")!)).toBe(
      "No attachments",
    );
  });

  it("shows just the Add tile when editable and empty", async () => {
    network.rows = [];
    const { root } = mount();
    await settle();
    expect(tiles(root)).toHaveLength(0);
    expect(text(root.querySelector("[data-slot=add]")!)).toBe("Add");
  });

  it("refetches when the record's modified changes", async () => {
    const { doc } = mount();
    await settle();
    const [resource] = network.instances;
    expect(resource.reload).toHaveBeenCalledTimes(1);
    doc.value = { ...doc.value, modified: "2" };
    await settle();
    expect(network.instances).toHaveLength(1);
    expect(resource.reload).toHaveBeenCalledTimes(2);
  });

  it("deletes a file after the confirm, through remove_attach", async () => {
    const { root } = mount();
    await settle();
    root.querySelectorAll<HTMLButtonElement>("[data-slot=delete]")[0].click();
    await settle();
    expect(document.body.textContent).toContain("Delete quote.pdf?");
    const confirm = [...document.body.querySelectorAll("button")].find(
      (button) => text(button) === "Delete",
    )!;
    confirm.click();
    await settle();
    expect(network.call).toHaveBeenCalledWith(
      "frappe.desk.form.utils.remove_attach",
      { fid: "F3" },
    );
  });
});

describe("two galleries on one record", () => {
  it("both refresh after a delete in either", async () => {
    const doc = ref({ doctype: "Project", name: "PRJ-1", modified: "1" });
    host = document.createElement("div");
    document.body.appendChild(host);
    const gallery = (fieldname: string) =>
      h(AttachmentGalleryField, {
        field: { fieldname, fieldtype: "Attachment Gallery", label: fieldname },
        modelValue: null,
      });
    app = createApp({ render: () => h("div", [gallery("photos"), gallery("documents")]) });
    app.provide(DocKey, doc);
    app.mount(host);
    await settle();
    const [photos, documents] = network.instances;
    photos.reload.mockClear();
    documents.reload.mockClear();
    host.querySelectorAll<HTMLButtonElement>("[data-slot=delete]")[0].click();
    await settle();
    [...document.body.querySelectorAll("button")].find((button) => text(button) === "Delete")!.click();
    await settle();
    expect(photos.reload).toHaveBeenCalledTimes(1);
    expect(documents.reload).toHaveBeenCalledTimes(1);
  });
});

describe("a failed delete", () => {
  it("toasts the error", async () => {
    network.call.mockRejectedValueOnce(new Error("No permission"));
    const showError = vi
      .spyOn(toast, "error")
      .mockImplementation(() => "" as any);
    const { root } = mount();
    await settle();
    root.querySelectorAll<HTMLButtonElement>("[data-slot=delete]")[0].click();
    await settle();
    [...document.body.querySelectorAll("button")]
      .find((button) => text(button) === "Delete")!
      .click();
    await settle();
    expect(showError).toHaveBeenCalledWith("Could not delete quote.pdf");
    showError.mockRestore();
  });
});

describe("Attachment Gallery viewer", () => {
  it("opens on the image that was clicked", async () => {
    const { root } = mount();
    await settle();
    root.querySelectorAll<HTMLButtonElement>("[data-slot=image]")[1].click();
    await settle();
    const viewer = document.body.querySelector("[data-gallery-viewer]")!;
    expect(text(viewer)).toContain("site-front.jpg");
    expect(text(viewer)).toContain("2 of 2");
  });

  it("opens on an image click and the arrow keys move through the images", async () => {
    const { root } = mount();
    await settle();
    root.querySelector<HTMLButtonElement>("[data-slot=image]")!.click();
    await settle();
    const viewer = () => document.body.querySelector("[data-gallery-viewer]")!;
    expect(text(viewer())).toContain("site-back.png");
    expect(text(viewer())).toContain("1 of 2");
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight" }));
    await settle();
    expect(text(viewer())).toContain("site-front.jpg");
    expect(text(viewer())).toContain("2 of 2");
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight" }));
    await settle();
    expect(text(viewer())).toContain("1 of 2");
  });
});

describe("an Attachment Gallery panel row", () => {
  it("is one line: thumbnails of the images and the count", async () => {
    const { root } = mount({ panel: true });
    await settle();
    const control = root.querySelector("[data-slot=control]")!;
    expect(control.classList.contains("h-7")).toBe(true);
    expect(control.querySelectorAll("img")).toHaveLength(2);
    expect(text(control)).toBe("3 files");
    expect(root.querySelector("label")).toBeNull();
  });

  it('reads "Add files" when empty and editable, and "—" when read-only', async () => {
    network.rows = [];
    const { root } = mount({ panel: true });
    await settle();
    expect(text(root)).toBe("Add files");
    app!.unmount();
    const readOnly = mount({ panel: true, field: { readOnly: true } });
    await settle();
    expect(text(readOnly.root)).toBe("—");
  });

  it("opens the gallery in a dialog titled with the label", async () => {
    const { root } = mount({ panel: true });
    await settle();
    root.querySelector<HTMLButtonElement>("[data-slot=control]")!.click();
    await settle();
    const dialog = document.body.querySelector("[data-gallery-dialog]")!;
    expect(dialog.querySelectorAll("[data-slot=tile]")).toHaveLength(3);
    expect(document.body.textContent).toContain("Site photos");
  });
});
