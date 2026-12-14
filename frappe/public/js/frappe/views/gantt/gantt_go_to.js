/** The date someone typed, as {day, time}, or null when it is not one. Without a year it is the
 * nearest one: in December, "2 Feb" is in the next year. */
frappe.views.read_gantt_date = (text) => {
	const [, typed, time = ""] = text.trim().match(/^(.*?)(?:\s+(\d{1,2}:\d{2}(?::\d{2})?))?$/);
	const today = frappe.datetime.get_today();
	const word = typed.toLocaleLowerCase();
	if (["t", "today", __("Today").toLocaleLowerCase()].includes(word))
		return { day: today, time };
	if (["tomorrow", __("Tomorrow").toLocaleLowerCase()].includes(word))
		return { day: frappe.datetime.add_days(today, 1), time };
	const order = frappe.datetime
		.get_user_date_fmt()
		.toUpperCase()
		.replace(/[^DMY]+/g, "-");
	const short = order.replace("DD", "D").replace("MM", "M");
	const with_year = [order, short].flatMap((format) => [format, format.replace("YYYY", "YY")]);
	const months = ["MMM", "MMMM"];
	for (const month of months) {
		with_year.push(`DD-${month}-YYYY`, `D-${month}-YYYY`, `${month}-DD-YYYY`);
		with_year.push(`${month}-D-YYYY`, `${month}-YYYY`);
		with_year.push(`DD-${month}-YY`, `D-${month}-YY`, `${month}-DD-YY`, `${month}-D-YY`);
	}
	const without_year = [order, short].map((format) => format.replace(/-?YYYY-?/, ""));
	for (const month of months) {
		without_year.push(`DD-${month}`, `D-${month}`, `${month}-DD`, `${month}-D`, month);
	}
	const value = typed.replace(/[\s.,/-]+/g, "-");
	const read = (formats) =>
		[moment.locale(), "en"]
			.map((locale) => moment(value, formats, locale, true))
			.find((date) => date.isValid());
	let date = read(["YYYY-MM-DD", ...with_year]);
	if (!date) {
		date = read(without_year);
		if (!date) return null;
		const away = (other) => Math.abs(other.diff(moment()));
		date = [-1, 0, 1]
			.map((years) => date.clone().add(years, "years"))
			.reduce((best, other) => (away(other) < away(best) ? other : best));
	}
	const clock = time && moment(time, ["HH:mm:ss", "HH:mm", "H:mm:ss", "H:mm"], true);
	if (clock && !clock.isValid()) return null;
	return {
		day: date.locale("en").format("YYYY-MM-DD"),
		time: clock ? clock.format("HH:mm:ss") : "",
	};
};

frappe.views.show_not_a_date = (text) =>
	frappe.show_alert({
		message: __("{0} is not a date. Type it as {1}.", [
			frappe.utils.escape_html(text).bold(),
			frappe.datetime.get_user_date_fmt(),
		]),
		indicator: "orange",
	});

/** The desk datepicker, opened on the months: picking a month goes there, "Pick a day" opens the days. */
frappe.views.GanttGoTo = class GanttGoTo {
	/** `date` is on screen, `open_on` a date in the year it opens on, `first`..`last` the dates the Gantt can show; `rows` resolves to the
	 * first and last dates of its rows, or null; `on_go` gets YYYY-MM-DD. */
	constructor({ date, open_on = date, first, last, rows, on_go }) {
		this.$el = $('<div class="gantt-go-to"></div>');
		const to_date = (value) => moment(value).toDate();
		const go = (day) => on_go(day < first ? first : day > last ? last : day);
		this.add_date_field(go);
		this.picker = new AirDatepicker($("<div>").appendTo(this.$el)[0], {
			locale: frappe.ui.form.get_datepicker_locale(),
			firstDay: frappe.datetime.get_first_day_of_the_week_index(),
			view: "months",
			minView: "months",
			minDate: to_date(first),
			maxDate: to_date(last),
			startDate: to_date(open_on),
			onRenderCell: ({ date: cell, cellType }) => {
				const is_empty =
					this.rows &&
					(moment(cell).isBefore(this.rows.first, cellType) ||
						moment(cell).isAfter(this.rows.last, cellType));
				// marked, not selected: a click on a selected cell does nothing
				const is_shown = cellType !== "day" && moment(cell).isSame(date, cellType);
				return {
					classes: [is_shown && "-selected-", is_empty && "gantt-no-rows"]
						.filter(Boolean)
						.join(" "),
				};
			},
			buttons: [
				{
					content: __("Pick a day"),
					onClick: (picker) => {
						const { viewDate } = picker;
						picker.update({ view: "days", minView: "days", buttons: false });
						const opened_on = moment(viewDate).isSame(open_on, "year");
						picker.setViewDate(opened_on ? to_date(date) : viewDate);
					},
				},
			],
			onSelect: ({ date }) => {
				if (!date) return;
				go(moment(date).format("YYYY-MM-DD"));
			},
		});
		rows?.then((dates) => {
			this.rows = dates;
			if (dates && this.$el[0].isConnected) this.picker.update({});
		});
	}

	/** A date can be typed too; Enter goes there. */
	add_date_field(go) {
		const format = frappe.datetime.get_user_date_fmt();
		const control = frappe.ui.form.make_control({
			df: { fieldtype: "Data", fieldname: "date", placeholder: format },
			parent: $('<div class="gantt-go-to-date">').appendTo(this.$el),
			only_input: true,
			render_input: true,
		});
		control.$input.attr("aria-label", __("Go to a date")).on("keydown", (e) => {
			if (e.key !== "Enter") return;
			e.preventDefault();
			const text = control.$input.val().trim();
			if (!text) return;
			const date = frappe.views.read_gantt_date(text);
			if (date) go(date.day);
			else frappe.views.show_not_a_date(text);
		});
		// a phone's keyboard would cover the months
		if (!frappe.is_mobile()) setTimeout(() => control.$input.trigger("focus"));
	}
};
