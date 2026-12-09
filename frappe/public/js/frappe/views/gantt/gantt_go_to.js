/** The desk datepicker, opened on the months: picking a month goes there, "Pick a day" opens the days. */
frappe.views.GanttGoTo = class GanttGoTo {
	/**
	 * @param {Object} opts
	 * @param {string} opts.date A date on screen: its month is picked.
	 * @param {string} opts.first The first date the Gantt can show.
	 * @param {string} opts.last The last date the Gantt can show.
	 * @param {function} opts.on_go Gets the picked date as YYYY-MM-DD.
	 */
	constructor({ date, first, last, on_go }) {
		this.$el = $('<div class="gantt-go-to"></div>');
		const to_date = (value) => moment(value).toDate();
		this.picker = new AirDatepicker(this.$el[0], {
			locale: frappe.ui.form.get_datepicker_locale(),
			firstDay: frappe.datetime.get_first_day_of_the_week_index(),
			view: "months",
			minView: "months",
			minDate: to_date(first),
			maxDate: to_date(last),
			startDate: to_date(date),
			// marked, not selected: a click on a selected cell does nothing
			onRenderCell: ({ date: cell, cellType }) =>
				["month", "year"].includes(cellType) && moment(cell).isSame(date, cellType)
					? { classes: "-selected-" }
					: undefined,
			buttons: [
				{
					content: __("Pick a day"),
					onClick: (picker) =>
						picker.update({ view: "days", minView: "days", buttons: false }),
				},
			],
			onSelect: ({ date }) => {
				if (!date) return;
				const day = moment(date).format("YYYY-MM-DD");
				on_go(day < first ? first : day > last ? last : day);
			},
		});
	}
};
