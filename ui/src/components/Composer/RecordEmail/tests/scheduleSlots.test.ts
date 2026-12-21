// Schedule send's clocks: slots and labels on the reader's, `send_after` on the site's.
import { afterEach, describe, expect, it, vi } from "vitest";
import { dayjs, setConfig } from "frappe-ui";
import {
  emailSchedule,
  pickedTime,
  readerZone,
  scheduleGroups,
  systemZone,
} from "../scheduleSlots";

const SITE = "America/New_York";
const READER = "Asia/Kolkata";
// 08:30 in Kolkata, 22:00 the day before in New York.
const NOW = "2026-12-02T03:00:00Z";

function zones(site: string | null, reader: string | null) {
  setConfig("systemTimezone", site);
  setConfig("localTimezone", reader);
}

afterEach(() => {
  zones(null, null);
  delete (globalThis as any).frappe;
});

describe("schedule slots", () => {
  it("offers today's slots ahead of now on the reader's clock, sent on the site's", () => {
    zones(SITE, READER);
    const pick = vi.fn();
    const groups = scheduleGroups(dayjs(NOW).tz(readerZone()), pick);

    expect(groups.map((group) => group.label)).toEqual(["Today", "Tomorrow"]);
    expect(groups[0].items.map((item) => item.suffix)).toEqual([
      "9:00 AM",
      "1:00 PM",
      "6:00 PM",
    ]);
    groups[0].items[0].onClick();
    expect(emailSchedule(pick.mock.lastCall![0])).toEqual({
      sendAfter: "2026-12-01 22:30:00",
      label: "Wed, 2 Dec, 9:00 AM",
    });
  });

  it("leaves out today's slots that have passed", () => {
    zones(SITE, READER);
    const evening = dayjs("2026-12-02T11:00:00Z").tz(READER);
    const groups = scheduleGroups(evening, vi.fn());
    expect(groups[0].items.map((item) => item.label)).toEqual(["Evening"]);
  });
});

describe("a picked date and time", () => {
  it("is read on the site's clock, as DateTimePicker emits it, and sent unchanged", () => {
    zones(SITE, READER);
    // DateTimePicker turns the reader's 10:00 in Kolkata into the site's clock.
    const emitted = dayjs
      .tz("2026-12-10 10:00:00", READER)
      .tz(SITE)
      .format("YYYY-MM-DD HH:mm:ss");
    expect(emitted).toBe("2026-12-09 23:30:00");

    expect(emailSchedule(pickedTime(emitted))).toEqual({
      sendAfter: "2026-12-09 23:30:00",
      label: "Thu, 10 Dec, 10:00 AM",
    });
    expect(pickedTime(emitted).isSame(dayjs("2026-12-10T04:30:00Z"))).toBe(
      true
    );
  });

  it("is read on the browser's clock when frappe-ui has no system zone, and sent on the boot's", () => {
    (globalThis as any).frappe = { boot: { time_zone: { system: SITE } } };
    // The test browser runs on UTC.
    expect(emailSchedule(pickedTime("2026-12-10 04:30:00")).sendAfter).toBe(
      "2026-12-09 23:30:00"
    );
  });
});

describe("the site's zone", () => {
  it("is frappe-ui's systemTimezone first", () => {
    (globalThis as any).frappe = { boot: { time_zone: { system: "UTC" } } };
    zones(SITE, null);
    expect(systemZone()).toBe(SITE);
  });

  it("falls back to the Frappe page's boot", () => {
    (globalThis as any).frappe = { boot: { time_zone: { system: SITE } } };
    expect(systemZone()).toBe(SITE);
    (globalThis as any).frappe = { boot: { sysdefaults: { time_zone: READER } } };
    expect(systemZone()).toBe(READER);
  });

  it("is required to schedule", () => {
    expect(systemZone()).toBeNull();
    expect(() => emailSchedule(dayjs(NOW))).toThrow(/systemTimezone/);
  });
});
