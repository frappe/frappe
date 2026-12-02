import { getConfig, type Dayjs } from "frappe-ui";
import { translate as __ } from "../../../utils/translate";
import type { ActionMenuGroup } from "../../ActionMenu/types";
import type { EmailSchedule } from "./emailPost";

const SLOTS = [
  { label: "Morning", hour: 9, icon: "lucide-sunrise" },
  { label: "Afternoon", hour: 13, icon: "lucide-sun" },
  { label: "Evening", hour: 18, icon: "lucide-sunset" },
];

/** The reader's own zone, in which the slots and the custom picker read. */
export function readerZone(): string {
  return (
    getConfig("localTimezone") ||
    Intl.DateTimeFormat().resolvedOptions().timeZone
  );
}

/** A time the reader picked, as `make` takes it: on the site's clock, with a label in the reader's. */
export function emailSchedule(time: Dayjs): EmailSchedule {
  const site = getConfig("systemTimezone");
  return {
    sendAfter: (site ? time.tz(site) : time).format("YYYY-MM-DD HH:mm:ss"),
    label: time.format("ddd, D MMM, h:mm A"),
  };
}

/** Today's slots still ahead of `now`, then tomorrow's. */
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
  return SLOTS.map((slot) => ({
    ...slot,
    time: day.hour(slot.hour).minute(0).second(0),
  }))
    .filter(({ time }) => time.isAfter(after))
    .map(({ label, icon, time }) => ({
      label: __(label),
      icon,
      suffix: time.format("h:mm A"),
      onClick: () => pick(time),
    }));
}
