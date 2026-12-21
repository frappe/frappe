frappe.views.calendar["Event"] = {
	field_map: {
		start: "starts_on",
		end: "ends_on",
		id: "name",
		allDay: "all_day",
		title: "subject",
		status: "event_type",
		color: "color",
	},
	style_map: {
		Public: "success",
		Private: "info",
	},
	gantt_statuses: {
		done: ["Completed", "Closed"],
		stopped: ["Cancelled"],
		never_late: true,
	},
	get_events_method: "frappe.desk.doctype.event.event.get_events",
};
