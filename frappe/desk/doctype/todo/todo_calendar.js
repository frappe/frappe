// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
// License: GNU General Public License v3. See license.txt

frappe.views.calendar["ToDo"] = {
	field_map: {
		start: "date",
		end: "date",
		id: "name",
		title: "description",
		allDay: "allDay",
		assigned_to: "allocated_to",
	},
	gantt: true,
	gantt_statuses: {
		done: ["Closed"],
		stopped: ["Cancelled"],
	},
	gantt_reference: {
		doctype: "reference_type",
		name: "reference_name",
		// the text assign_to.py gives an assignment without one
		is_standard: ({ description, reference_type, reference_name }) => {
			const text = frappe.utils.html2text(description || "").trim();
			const about = [reference_type, reference_name];
			return [
				__("Assignment for {0} {1}", about),
				`Assignment for ${about.join(" ")}`,
			].includes(text);
		},
	},
	filters: [
		{
			fieldtype: "Link",
			fieldname: "reference_type",
			options: "Task",
			label: __("Task"),
		},
		{
			fieldtype: "Dynamic Link",
			fieldname: "reference_name",
			options: "reference_type",
			label: __("Task"),
		},
	],
	get_events_method: "frappe.desk.calendar.get_events",
};
