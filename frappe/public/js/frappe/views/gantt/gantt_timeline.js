import { Timeline, STATES as STATE_KEYS } from "frappe-gantt/timeline";

frappe.provide("frappe.views");

/** The value's date and clock time, in UTC: every day has 24 hours there, also when the clocks change. */
export const wall_time = (value) =>
	typeof value === "string" ? moment.utc(value) : moment(value).utc(true);

const TEXTS = {
	state_late: __("Late"),
	state_late_meaning: __("Past its end date and not done"),
	state_risk: __("At risk"),
	state_risk_meaning: __("Waits for a late row, should have started, or ends too late"),
	state_active: __("In progress"),
	state_active_meaning: __("Its start has passed and it is not late"),
	state_planned: __("Not started"),
	state_planned_meaning: __("Starts later, or is due today"),
	state_draft: __("Draft"),
	state_draft_meaning: __("Not submitted yet"),
	state_done: __("Done"),
	state_done_meaning: __("Finished"),
	state_stopped: __("Stopped"),
	state_stopped_meaning: __("Cancelled or stopped"),
	add_on: __("Add {0} on {1}"),
	add_on_date: __("Add on {0}"),
	today: __("{0} · Today"),
	close_all_groups: __("Close all groups"),
	open_all_groups: __("Open all groups"),
	count_of: __("{0} of {1}"),
	on_leave_band: __("On leave · {0}"),
	filter: __("Filter"),
	days_late: __("{0}d late"),
	late: __("late"),
	waits_for: __("waits for {0}"),
	end_before_start: __("end is before start"),
	no_end_date: __("no end date"),
	new: __("new"),
	on_leave_more: __("{0} on leave {1}, and {2} more"),
	on_leave: __("{0} on leave {1}"),
	on_leave_days: __("on leave {0}"),
	on_leave_today: __("on leave today"),
	moved: __("moved"),
	days_later: __("{0}d later"),
	days_earlier: __("{0}d earlier"),
	moved_by: __("moved by {0}"),
	days_later_by: __("{0}d later by {1}"),
	days_earlier_by: __("{0}d earlier by {1}"),
	one_row_here: __("1 row in these dates"),
	rows_here: __("{0} rows in these dates"),
	date_to: __("{0} to {1}"),
	starts_before: __("starts before {0} ends"),
	started_before_end: __("{0} starts before it ends"),
	clashes_with: __("clashes with {0}"),
	clashes_with_more: __("clashes with {0} and {1} more"),
	clash_count: __("{0} clashing"),
	ends_after: __("ends after {0} starts"),
	moves_to: __("moves {0} to {1}"),
	moves_rows: __("moves {0} rows"),
	day_off: __("{0} is a day off"),
	loading_earlier: __("Loading earlier dates…"),
	loading_later: __("Loading later dates…"),
	was: __("Was {0}"),
};

/** What each colour on a Gantt means, in the order the colour key lists them. */
export const STATES = Object.fromEntries(
	STATE_KEYS.map((key) => [
		key,
		{ label: TEXTS[`state_${key}`], meaning: TEXTS[`state_${key}_meaning`] },
	])
);

frappe.views.gantt_states = STATES;

const tooltip = {
	make(anchor) {
		const tooltip = new frappe.ui.Tooltip(anchor, { text_align: "start" });
		return {
			set_text: (text) => tooltip.set_text(text),
			show: (now) => (now ? tooltip.schedule(0) : tooltip.onenter()),
			hide: () => tooltip.hide(),
		};
	},
	delegate(root, selector) {
		return frappe.ui.Tooltip.delegate(root, selector, { only_on_overflow: true });
	},
};

const add_menu = {
	make({ on_close }) {
		// not the timeline, where a right click is for the browser's own menu
		const menu = new frappe.ui.ContextMenu({
			target: document.createElement("div"),
			on_close,
		});
		return {
			open(items, x, y) {
				menu.set_options(items);
				menu.open_at(x, y);
			},
		};
	},
};

/** The Gantt view's timeline, drawn by frappe-gantt with the desk's texts, dates, buttons and menus. */
frappe.views.GanttTimeline = class GanttTimeline extends Timeline {
	constructor(opts) {
		super({
			texts: TEXTS,
			language: frappe.boot.lang,
			month_first: frappe.datetime.get_user_date_fmt().startsWith("mm"),
			week_start: moment.localeData().firstDayOfWeek(),
			today: () => frappe.datetime.get_today(),
			now: () => frappe.datetime.now_datetime(),
			button_html: (button) => frappe.ui.button.html(button),
			icon_html: (name, size) => frappe.utils.icon(name, size),
			format_number: (number) => format_number(number, null, 0),
			user_name: (user) => frappe.user_info(user).fullname,
			tooltip,
			add_menu,
			...opts,
		});
	}
};
