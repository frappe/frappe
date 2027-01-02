import { dayjs, getConfig, type Dayjs } from "frappe-ui";
import { translate as __ } from "../../../utils/translate";
import type { ActionMenuGroup } from "../../ActionMenu/types";
import type { EmailSchedule } from "./emailPost";

function slots() {
  return [
    { label: __("Morning"), hour: 9, icon: "lucide-sunrise" },
    { label: __("Afternoon"), hour: 13, icon: "lucide-sun" },
    { label: __("Evening"), hour: 18, icon: "lucide-sunset" },
  ];
}

function browserZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone;
}

/** The reader's own zone, in which the slots and the labels read. */
export function readerZone(): string {
  return getConfig("localTimezone") || browserZone();
}

/**
 * The site's zone, which the server reads `send_after` in: frappe-ui's `systemTimezone`, else
 * the Frappe page's boot. `null` when neither has it, and then the writer offers no schedule send.
 */
export function systemZone(): string | null {
  const boot = (globalThis as any).frappe?.boot;
  return (
    getConfig("systemTimezone") ||
    boot?.time_zone?.system ||
    boot?.sysdefaults?.time_zone ||
    null
  );
}

/** A time as `make` takes it: `sendAfter` on the site's clock, `label` on the reader's. */
export function emailSchedule(time: Dayjs): EmailSchedule {
  const site = systemZone();
  if (!site)
    throw new Error(
      "Schedule send needs the site's time zone: set frappe-ui's systemTimezone"
    );
  return {
    sendAfter: time.tz(site).format("YYYY-MM-DD HH:mm:ss"),
    label: time.tz(readerZone()).format("ddd, D MMM, h:mm A"),
  };
}

/**
 * The time frappe-ui's `DateTimePicker` emitted: on the site's clock when frappe-ui has
 * `systemTimezone`, else on the browser's, as the picker shows it.
 */
export function pickedTime(value: string): Dayjs {
  return dayjs.tz(value, getConfig("systemTimezone") || browserZone());
}

/** Today's slots still ahead of `now`, then tomorrow's, in `now`'s zone. */
export function scheduleGroups(
  now: Dayjs,
  pick: (time: Dayjs) => void
): ActionMenuGroup[] {
  const today = slotItems(now, now, pick);
  const tomorrow = slotItems(now.add(1, "day"), now, pick);
  return [
    ...(today.length ? [{ label: __("Today"), items: today }] : []),
    { label: __("Tomorrow"), items: tomorrow },
  ];
}

function slotItems(day: Dayjs, after: Dayjs, pick: (time: Dayjs) => void) {
  return slots()
    .map((slot) => ({
      ...slot,
      time: day.hour(slot.hour).minute(0).second(0),
    }))
    .filter(({ time }) => time.isAfter(after))
    .map(({ label, icon, time }) => ({
      label,
      icon,
      suffix: time.format("h:mm A"),
      onClick: () => pick(time),
    }));
}
