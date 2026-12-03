// @vitest-environment happy-dom
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApp, h } from "vue";

const resource = vi.hoisted(() => ({ params: null, update: vi.fn(), reload: vi.fn() }));
vi.mock("frappe-ui", () => ({
  Combobox: { render: () => h("div") },
  frappeRequest: vi.fn(),
  debounce: (fn) => fn,
  createResource: (options) => {
    resource.params = options.params;
    return resource;
  },
}));
import Link from "../Link.vue";

const cleanup = [];
afterEach(() => {
  cleanup.splice(0).forEach((stop) => stop());
  vi.clearAllMocks();
});

function mountLink(props) {
  const app = createApp(Link, { doctype: "DocType", filters: { istable: 0 }, ...props });
  app.mount(document.createElement("div"));
  cleanup.push(() => app.unmount());
}

describe("link search", () => {
  it("searches with the given query", () => {
    mountLink({ query: "app.api.doctypes" });
    expect(resource.params.query).toBe("app.api.doctypes");
    expect(resource.update).toHaveBeenLastCalledWith({
      params: { txt: "", doctype: "DocType", filters: { istable: 0 }, query: "app.api.doctypes" },
    });
  });

  it("uses the doctype's own search without a query", () => {
    mountLink({});
    expect(resource.update.mock.lastCall[0].params).not.toHaveProperty("query");
  });
});
