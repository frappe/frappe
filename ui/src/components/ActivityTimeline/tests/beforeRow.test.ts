// The before-row slot draws a line above a row and tells it which row is above.
import { afterEach, describe, expect, it } from "vitest";
import { createApp, h, nextTick, type App } from "vue";
import ActivityTimeline from "../ActivityTimeline.vue";

let app: App | undefined;

afterEach(() => {
  app?.unmount();
  app = undefined;
  document.body.innerHTML = "";
});

const row = (key: string, extra = {}) => ({
  type: "note",
  key,
  timestamp: "2026-12-01 10:00:00",
  data: null,
  ...extra,
});

async function render(activities: unknown[], paginate?: unknown) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({
    render: () =>
      h(
        ActivityTimeline,
        { activities, paginate } as never,
        {
          "before-row": ({ activity, previous }: any) =>
            activity.from_record && !previous?.from_record
              ? h("p", { class: "band" }, `from ${activity.from_record.name}`)
              : null,
          "item-note": ({ activity }: any) => h("span", activity.key),
        }
      ),
  });
  app.mount(host);
  await nextTick();
  return host;
}

describe("before-row slot", () => {
  const lead = { from_record: { doctype: "CRM Lead", name: "LEAD-1" } };

  it("draws one band over a run of rows from another record", async () => {
    const host = await render([row("a", lead), row("b", lead), row("c")]);
    const bands = host.querySelectorAll(".band");
    expect(bands).toHaveLength(1);
    expect(bands[0].closest(".activity")?.id).toBe("a");
  });

  it("skips the Load More row when it names the row above", async () => {
    const paginate = {
      hasNextPage: true,
      isFetchingNextPage: false,
      fetchNextPage: () => {},
      isPagedRow: (activity: { key: string }) => activity.key === "b",
      loadMore: { position: "inline" },
    };
    const host = await render([row("a", lead), row("b", lead)], paginate);
    expect(host.querySelectorAll(".band")).toHaveLength(1);
    expect(host.querySelector("#load-more")).not.toBeNull();
  });
});
