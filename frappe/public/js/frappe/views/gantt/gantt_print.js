import { STATES } from "./gantt_timeline.js";

frappe.provide("frappe.views");

// how many rows print at most
const MAX_ROWS = 2500;
// more pages than this don't print, and the preview draws only the first ones
const MAX_PAGES = 500;
const PREVIEW_PAGES = 30;
// sizes are in mm
const PAPER = { A4: [297, 210], A3: [420, 297], Letter: [279.4, 215.9] };
const MARGIN = 10;
const HEADER = 14;
const SCALE = 8;
const ROW = 6;
const NAME = 52;
const LEGEND = 6;
const GAP = 3;
// how wide a day is when the dates keep their size
const DAY_MM = { Hour: 24, Day: 6, Week: 1.6, Month: 0.5 };
const MM_PER_PX = 25.4 / 96;
// about how wide a character of a bar's name is
const CHAR_MM = 1.05;

const escape = (text) => frappe.utils.escape_html(String(text ?? ""));
const mm = (value) => `${+value.toFixed(2)}mm`;

/** Prints the Gantt or saves it as a PDF: every row of its filters in the dates picked, on pages. */
frappe.views.GanttPrint = class GanttPrint {
	constructor(view) {
		this.view = view;
		this.timeline = view.timeline;
		this.screen = view.screen || view.window;
		this.fit = "width";
		this.orientation = "landscape";
		this.rows = [];
		this.letter_heads = {};
		this.sizes = {};
		this.refresh = frappe.utils.debounce(() => this.render(), 100);
	}

	async open() {
		// a failed request has shown its error
		const asked = [this.fetch_letter_heads(), this.fetch_plan()].map((p) =>
			Promise.resolve(p).catch(() => null)
		);
		const [names, plan] = await Promise.all(asked);
		this.plan = plan;
		this.make_dialog(names || []);
		this.dialog.show();
		this.load();
	}

	get title() {
		return this.view.page_title;
	}

	get field_map() {
		return this.view.calendar_settings.field_map;
	}

	label(fieldname) {
		return frappe.meta.get_translated_label(this.view.doctype, fieldname);
	}

	fetch_letter_heads() {
		if (!frappe.model.can_read("Letter Head")) return [];
		const filters = { letter_head_for: "Report", disabled: 0 };
		return frappe.db.get_list("Letter Head", { filters, pluck: "name", limit: 0 });
	}

	/** The first and last dates of the rows of the filters; null without any. */
	async fetch_plan() {
		const { view } = this;
		const { start, end } = this.field_map;
		if (view.is_masked(start) || view.meta.is_virtual) return null;
		const fields = [
			{ MIN: start, as: "first" },
			{ MAX: start, as: "last_start" },
		];
		if (view.has_end_field) fields.push({ MAX: end, as: "last_end" });
		const filters = [...view.get_filters_for_args(), [view.doctype, start, "is", "set"]];
		const [row] = await view.fetch_rows({ doctype: view.doctype, fields, filters });
		const day = (fieldname, value) => view.shown_date(fieldname, value)?.slice(0, 10);
		const first = row && day(start, row.first);
		if (!first) return null;
		const last = [day(start, row.last_start), view.has_end_field && day(end, row.last_end)]
			.filter(Boolean)
			.sort()
			.at(-1);
		return { from: view.within_limits(first), to: view.within_limits(last) };
	}

	default_letter_head(names) {
		const company = frappe.defaults.get_default("company");
		const name =
			locals[":Company"]?.[company]?.default_letter_head_report ||
			frappe.defaults.get_default("letter_head_report");
		return names.includes(name) ? name : "";
	}

	/** The columns that can print beside the name, from the fields this Gantt has. */
	get_columns() {
		const { start, end, progress } = this.field_map;
		const status = frappe.meta.get_docfield(this.view.doctype, "status");
		const day = (date) => (date ? this.timeline.format_days(date, date) : "");
		return [
			{
				key: "start",
				label: this.label(start),
				short: this.view.has_end_field ? __("Start") : __("Date"),
				width: 17,
				value: (task) => day(task.start),
			},
			this.view.has_end_field && {
				key: "end",
				label: this.label(end),
				short: __("End"),
				width: 17,
				value: (task) => (task.point ? "" : day(task.end)),
			},
			{
				key: "assigned",
				label: this.label("_assign"),
				width: 30,
				value: (task) =>
					task.assigned.map((user) => frappe.user.full_name(user)).join(", "),
			},
			{
				key: "status",
				label: status ? this.label("status") : __("Status"),
				width: 17,
				value: (task) => task.status || "",
			},
			this.progress_field(progress) && {
				key: "progress",
				label: this.label(progress),
				short: "%",
				width: 10,
				right: true,
				value: (task) => (task.point ? "" : `${Math.round(flt(task.progress))}%`),
			},
		].filter(Boolean);
	}

	progress_field(fieldname) {
		return (
			typeof fieldname === "string" && frappe.meta.get_docfield(this.view.doctype, fieldname)
		);
	}

	get name_label() {
		const fieldname = this.field_map.title || this.view.meta.title_field;
		return fieldname ? this.label(fieldname) : __(this.view.doctype);
	}

	date_options() {
		const range = ({ from, to }) => this.timeline.format_days(from, to);
		const options = [{ value: "screen", label: __("On screen · {0}", [range(this.screen)]) }];
		if (this.plan) {
			options.push({ value: "plan", label: __("Whole plan · {0}", [range(this.plan)]) });
		}
		options.push({ value: "custom", label: __("Choose dates") });
		return options;
	}

	make_dialog(names) {
		const paper = locals[":Print Settings"]["Print Settings"].pdf_page_size;
		this.columns = this.get_columns();
		this.dialog = new frappe.ui.Dialog({
			title: __("Print"),
			size: "extra-large",
			sheet_on_mobile: true,
			primary_action_label: __("Download PDF"),
			primary_action: () => this.download(),
		});
		this.dialog.$wrapper.find(".modal-dialog").addClass("gantt-print-dialog");
		this.dialog.on("hidden", () => this.dialog.$wrapper.remove());
		if (!frappe.is_mobile()) {
			this.dialog.set_secondary_action(() => this.print());
			this.dialog.set_secondary_action_label(__("Print"));
		}
		this.controls = {};
		const $options = $('<div class="gantt-print-options">');
		const load = () => this.load();
		const refresh = () => this.refresh();
		const label = (text) => $('<div class="control-label">').text(text);
		const pair = (...parts) => $('<div class="gantt-print-pair">').append(...parts);
		const list = (text, checks) =>
			$('<div class="gantt-print-checks">').append(
				label(text),
				checks.map(([fieldname, text, value]) =>
					this.control({ fieldtype: "Check", fieldname, label: text }, value, refresh)
				)
			);
		this.$custom = pair(
			this.control(
				{ fieldtype: "Date", fieldname: "from_date", label: __("From") },
				this.screen.from,
				load
			),
			this.control(
				{ fieldtype: "Date", fieldname: "to_date", label: __("To") },
				this.screen.to,
				load
			)
		).addClass("hidden");
		this.$note = $('<div class="text-sm text-ink-gray-5 hidden">').text(
			__("The dates keep their size and go on to more pages, to tape side by side.")
		);
		$options.append(
			this.control(
				{
					fieldtype: "Select",
					fieldname: "dates",
					label: __("Dates"),
					options: this.date_options(),
				},
				"screen",
				() => {
					this.$custom.toggleClass("hidden", this.value("dates") !== "custom");
					load();
				}
			),
			this.$custom,
			this.control(
				{
					fieldtype: "Select",
					fieldname: "letter_head",
					label: __("Letter Head"),
					options: [
						...names.map((name) => ({ value: name, label: name })),
						{ value: "", label: __("No Letter Head") },
					],
				},
				this.default_letter_head(names),
				refresh
			),
			pair(
				this.control(
					{
						fieldtype: "Select",
						fieldname: "paper",
						label: __("Paper"),
						options: Object.keys(PAPER),
					},
					PAPER[paper] ? paper : "A4",
					refresh
				),
				this.tab_buttons("fit", __("Fit"), [
					{ label: __("Width"), value: "width" },
					{ label: __("None"), value: "none" },
				])
			),
			this.tab_buttons("orientation", __("Orientation"), [
				{ label: __("Landscape"), value: "landscape" },
				{ label: __("Portrait"), value: "portrait" },
			]),
			list(__("Columns"), [
				["title_column", this.name_label, 1],
				...this.columns.map((column) => [column.key, column.label, 0]),
			]),
			list(__("Show"), [
				["today_line", __("Today line"), 1],
				["legend", __("Colour key"), 1],
				["late_only", __("Only late rows"), 0],
			]),
			this.$note
		);
		this.frame = document.createElement("iframe");
		this.frame.className = "gantt-print-frame";
		this.frame.title = __("Preview");
		this.frame.addEventListener("load", () => this.restore_scroll());
		// a phone's sheet is laid out after the first pages are drawn
		new ResizeObserver(() => {
			const width = this.frame.clientWidth;
			if (this.layout && width && width !== this.drawn_width) this.draw_preview();
		}).observe(this.frame);
		this.dialog.$body
			.addClass("gantt-print")
			.append($options, $('<div class="gantt-print-preview">').append(this.frame));
		this.$summary = $('<span class="gantt-print-summary text-sm text-ink-gray-5">');
		this.dialog.footer.prepend(this.$summary);
	}

	/** A desk control with its value; `onchange` runs only for the user's changes. */
	control(df, value, onchange) {
		const $wrapper = $("<div>");
		const control = frappe.ui.form.make_control({
			df: { ...df, onchange: () => control.ready && onchange() },
			parent: $wrapper,
			render_input: true,
		});
		this.controls[df.fieldname] = control;
		Promise.resolve(control.set_value(value)).then(() => (control.ready = true));
		return $wrapper;
	}

	tab_buttons(fieldname, text, options) {
		const buttons = new frappe.ui.TabButtons({
			label: text,
			options,
			value: this[fieldname],
			on_change: (value) => {
				this[fieldname] = value;
				this.refresh();
			},
		});
		return $("<div>").append($('<div class="control-label">').text(text), buttons.$el);
	}

	value(fieldname) {
		return this.controls[fieldname].get_value();
	}

	get span() {
		const dates = this.value("dates");
		if (dates === "plan" && this.plan) return this.plan;
		const [from, to] = [this.value("from_date"), this.value("to_date")];
		if (dates === "custom" && from && to && from <= to) return { from, to };
		return this.screen;
	}

	/** Loads the rows and holidays of the dates picked, then draws the pages. */
	async load() {
		const { span } = this;
		const key = JSON.stringify(span);
		if (key === this.loaded) return this.refresh();
		this.loaded = key;
		const asked = (this.asked = (this.asked || 0) + 1);
		this.loading = true;
		this.refresh();
		try {
			const [rows] = await Promise.all([
				this.fetch_rows(span),
				this.view.load_calendar(span.from, span.to, span),
			]);
			if (asked !== this.asked) return;
			this.rows = rows;
		} catch {
			// the request has shown its error
			if (asked === this.asked) this.loaded = null;
		}
		if (asked !== this.asked) return;
		this.loading = false;
		this.refresh();
	}

	/** Every row in these dates, also those of closed groups; a group's heading comes before its rows. */
	async fetch_rows(span) {
		const { view } = this;
		const fieldname = view.group_field;
		const args = view.with_dates(view.get_grouped_args(), span);
		Object.assign(args, { start: 0, page_length: MAX_ROWS + 1 });
		const [rows, found] = await Promise.all([
			view.fetch_rows(args),
			fieldname && view.ask_groups(span, { limit: MAX_ROWS }),
		]);
		this.more = rows.length > MAX_ROWS;
		this.count = Math.min(rows.length, MAX_ROWS);
		const tasks = rows.slice(0, MAX_ROWS).map((row) => [row, view.make_task(row)]);
		if (!fieldname) return tasks.map(([, task]) => ({ type: "task", task }));
		const groups = new Map(found.groups.map((group) => [group.key, { ...group, tasks: [] }]));
		for (const [row, task] of tasks) {
			for (const key of view.group_keys(row)) {
				if (!groups.has(key)) groups.set(key, { key, value: key, tasks: [] });
				groups.get(key).tasks.push(task);
			}
		}
		return [...groups.values()]
			.filter((group) => group.tasks.length)
			.flatMap(({ value, title, tasks }) => [
				{
					type: "group",
					label: view.group_helper.label_text({ fieldname, value, title }),
				},
				...tasks.map((task) => ({ type: "task", task })),
			]);
	}

	/** The filters and the grouping, in words. */
	filters_text() {
		const { view } = this;
		const texts = view.filter_area.get().map(([doctype, fieldname, condition, value]) => {
			const label = frappe.meta.get_translated_label(doctype, fieldname);
			const df = frappe.meta.get_docfield(doctype, fieldname);
			if (condition === "is") {
				return value === "set" ? __("{0} is set", [label]) : __("{0} is not set", [label]);
			}
			const values = Array.isArray(value) ? value : [value];
			const text = (value) => {
				if (fieldname === "_assign") {
					return frappe.user.full_name(String(value).replace(/^%|%$/g, ""));
				}
				// "%x" ends with x and "x%" starts with it; only "%x%" reads as plain x
				if (condition.includes("like"))
					return String(value ?? "").replace(/^%(.*)%$/, "$1");
				if (condition.toLowerCase() === "timespan") {
					return __(frappe.utils.to_title_case(value));
				}
				if (df?.fieldtype === "Check") return cint(value) ? __("Yes") : __("No");
				if (["Date", "Datetime"].includes(df?.fieldtype)) {
					return frappe.datetime.str_to_user(String(value).slice(0, 10));
				}
				return frappe.utils.html2text(String(frappe.format(value, df) ?? ""));
			};
			const shown =
				condition === "Between" && values.length === 2
					? __("{0} to {1}", values.map(text))
					: values.map(text).join(", ");
			return condition === "=" || condition === "in"
				? __("{0}: {1}", [label, shown])
				: __("{0} {1} {2}", [label, this.condition_label(fieldname, condition), shown]);
		});
		if (view.group_field) {
			texts.push(__("Grouped by {0}", [this.label(view.group_field)]));
		}
		return texts.join(" · ");
	}

	/** A condition as its filter row names it, as "Before" for a date. */
	condition_label(fieldname, condition) {
		const filter = this.view.filter_area.filter_list?.filters?.find(
			(filter) =>
				filter.field?.df.fieldname === fieldname && filter.get_condition() === condition
		);
		return filter ? filter.get_condition_label(condition) : __(condition);
	}

	/** The letter head picked, with how tall its header and footer are at this width. */
	async get_letter_head(width) {
		const name = this.value("letter_head");
		if (!name) return null;
		this.letter_heads[name] ??= frappe
			.xcall("frappe.utils.print_format.render_letterhead_for_print", {
				letterhead: name,
				doc: { company: frappe.defaults.get_default("company") },
			})
			.then(
				(parts) => parts || {},
				() => {
					delete this.letter_heads[name];
					return {};
				}
			);
		const parts = await this.letter_heads[name];
		const key = `${name} ${width}`;
		this.sizes[key] ??= this.measure(parts, width);
		return { ...parts, ...(await this.sizes[key]) };
	}

	/** How tall the header and footer are, in mm, drawn as they print. */
	measure({ header = "", footer = "" }, width) {
		return new Promise((resolve) => {
			const frame = document.createElement("iframe");
			frame.className = "gantt-print-measure";
			frame.setAttribute("aria-hidden", "true");
			frame.tabIndex = -1;
			const part = (html) =>
				`<div class="gantt-print-measured" style="width: ${mm(width)}">${html}</div>`;
			frame.addEventListener(
				"load",
				() => {
					const parts = frame.contentDocument.querySelectorAll(".gantt-print-measured");
					const [head, foot] = [...parts].map(
						(el) => el.getBoundingClientRect().height * MM_PER_PX
					);
					frame.remove();
					resolve({ head: header ? head : 0, foot: footer ? foot : 0 });
				},
				{ once: true }
			);
			frame.srcdoc = this.document(
				part(`<div class="letter-head">${header}</div>`) +
					part(`<div class="letter-head-footer">${footer}</div>`)
			);
			document.body.append(frame);
		});
	}

	async render() {
		const id = (this.render_id = (this.render_id || 0) + 1);
		const values = Object.fromEntries(
			Object.entries(this.controls).map(([fieldname, control]) => [
				fieldname,
				control.get_value(),
			])
		);
		const [long, short] = PAPER[values.paper];
		const page =
			this.orientation === "landscape" ? { w: long, h: short } : { w: short, h: long };
		const head = await this.get_letter_head(page.w - MARGIN * 2);
		if (id !== this.render_id) return;
		this.layout = this.make_layout(values, page, head);
		this.update_texts();
		this.draw_preview();
	}

	make_layout(values, page, head) {
		const { span } = this;
		const columns = this.columns.filter((column) => values[column.key]);
		const names = Boolean(values.title_column);
		const name_width = (names ? NAME : 0) + columns.reduce((sum, c) => sum + c.width, 0);
		const chart = page.w - MARGIN * 2 - name_width;
		const days = frappe.datetime.get_day_diff(span.to, span.from) + 1;
		const day = this.fit === "width" ? chart / days : DAY_MM[this.timeline.zoom];
		const days_per_page = Math.max(1, Math.floor(chart / day + 1e-6));
		const head_height = head?.head ? head.head + GAP : 0;
		const foot_height = head?.foot ? head.foot + GAP : 0;
		const room =
			page.h -
			MARGIN * 2 -
			head_height -
			HEADER -
			SCALE -
			foot_height -
			(values.legend ? LEGEND : 0);
		const per_page = Math.max(2, Math.floor(room / ROW));
		const across = Math.ceil(days / days_per_page);
		const rows = values.late_only ? this.late_rows() : this.rows;
		const blocks = this.paginate(rows, per_page);
		const count = rows.length ? blocks.length * across : 0;
		const layout = {
			rows,
			page,
			head,
			foot_height,
			columns,
			names,
			name_width,
			chart,
			day,
			span,
			values,
			count,
		};
		if (!count || count > MAX_PAGES) return { ...layout, pages: [] };
		layout.pages = blocks.flatMap((rows) =>
			Array.from({ length: across }, (_, i) => {
				const from = frappe.datetime.add_days(span.from, i * days_per_page);
				const last = frappe.datetime.add_days(from, days_per_page - 1);
				return { rows, from, to: last < span.to ? last : span.to };
			})
		);
		return layout;
	}

	/** The late rows, and the headings of their groups. */
	late_rows() {
		const rows = [];
		let group = null;
		for (const row of this.rows) {
			if (row.type === "group") group = row;
			else if (row.task.late_days > 0) {
				if (group) rows.push(group);
				group = null;
				rows.push(row);
			}
		}
		return rows;
	}

	/** Rows in pages; a group's heading is not the last row of a page, and comes again on the next. */
	paginate(rows, per_page) {
		const pages = [];
		let page = [];
		let group = null;
		for (const row of rows) {
			if (row.type === "group") group = row;
			const full = page.length >= (row.type === "group" ? per_page - 1 : per_page);
			if (full) {
				pages.push(page);
				page = row.type === "task" && group ? [group] : [];
			}
			page.push(row);
		}
		pages.push(page);
		return pages;
	}

	update_texts() {
		const { count, page, pages, values, rows } = this.layout;
		const number = (n) => format_number(n, null, 0);
		const paper = __(this.value("paper"));
		const orientation = page.w > page.h ? __("landscape") : __("portrait");
		const late = new Set(rows.map((row) => row.task?.id).filter(Boolean)).size;
		const texts = [
			values.late_only
				? late === 1
					? __("1 late row")
					: __("{0} late rows", [number(late)])
				: this.more
				? __("The first {0} rows: use a filter for the others", [number(this.count)])
				: this.count === 1
				? __("1 row")
				: __("{0} rows", [number(this.count || 0)]),
		];
		const [from, to] = [this.value("from_date"), this.value("to_date")];
		if (this.value("dates") === "custom" && from && to && from > to) {
			texts.unshift(__("From is after To: these are the dates on screen"));
		}
		if (count > MAX_PAGES) {
			texts.push(__("{0} pages: choose fewer dates, or Fit to Width", [number(count)]));
		} else if (count) {
			texts.push(count === 1 ? __("1 page") : __("{0} pages", [number(count)]));
			texts.push(__("{0} {1}", [paper, orientation], "Paper size and orientation"));
		}
		this.$summary.text(this.loading ? __("Loading...") : texts.join(" · "));
		this.$note.toggleClass("hidden", this.fit !== "none");
		const busy = !pages.length || this.loading;
		this.dialog.get_primary_btn().prop("disabled", busy);
		this.dialog.get_secondary_btn().prop("disabled", busy);
	}

	draw_preview() {
		const { pages, page } = this.layout;
		const width = (this.drawn_width = this.frame.clientWidth) || 640;
		const zoom = Math.min(1, (width - 32) / (page.w / MM_PER_PX));
		const shown = pages.slice(0, PREVIEW_PAGES);
		const left = pages.length - shown.length;
		const note = (text) => `<p class="gantt-print-more">${escape(text)}</p>`;
		let more = left
			? note(__("{0} more pages print after these", [format_number(left, null, 0)]))
			: "";
		if (!this.loading && !this.layout.rows.length) {
			const { late_only } = this.layout.values;
			more = note(
				late_only ? __("Nothing late in these dates") : __("Nothing in these dates")
			);
		}
		const doc = this.frame.contentWindow?.document;
		if (doc?.body) this.scroll = doc.scrollingElement.scrollTop / (doc.body.scrollHeight || 1);
		this.frame.srcdoc = this.document(
			this.pages_html(shown) + more,
			`html { zoom: ${zoom}; overscroll-behavior: contain; } .print-format-gutter { padding: 16px 0; }`
		);
	}

	restore_scroll() {
		const doc = this.frame.contentDocument;
		if (this.scroll && doc?.body) {
			doc.scrollingElement.scrollTop = this.scroll * doc.body.scrollHeight;
		}
	}

	/** A whole printable page; `preview` is CSS for the dialog only. */
	document(content, preview = "") {
		const { page } = this.layout || { page: { w: 297, h: 210 } };
		return frappe.render_template("print_template", {
			title: this.title,
			content: `<style>${this.css(page)}${preview}</style>${content}`,
			base_url: frappe.urllib.get_base_url(),
			print_css: frappe.boot.print_css,
			lang: frappe.boot.lang,
			layout_direction: frappe.utils.is_rtl() ? "rtl" : "ltr",
			print_settings: {},
			columns: [],
			landscape: page.w > page.h,
		});
	}

	pages_html(pages) {
		return pages.map((page, i) => this.page_html(page, i)).join("");
	}

	page_html(p, index) {
		const { head, foot_height, span, names, columns, name_width, values, pages } = this.layout;
		const header = head?.header ? `<div class="letter-head gp-head">${head.header}</div>` : "";
		const footer = head?.footer
			? `<div class="letter-head-footer gp-foot">${head.footer}</div>`
			: "";
		const filters = this.filters_text();
		const dates = this.timeline.format_days(span.from, span.to);
		const today = frappe.datetime.get_today();
		const printed = __("Printed {0}", [this.timeline.format_days(today, today)]);
		const page_no = __("Page {0} of {1}", [index + 1, pages.length]);
		const legend =
			values.legend && index === pages.length - 1 ? this.legend_html(foot_height) : "";
		const name_head = name_width
			? `<div class="gp-names" style="width: ${mm(name_width)}">${
					names ? this.cell(this.name_label, NAME) : ""
			  }${columns
					.map((c) => this.cell(c.short || c.label, c.width, c.right))
					.join("")}</div>`
			: "";
		const scale = this.scale(p);
		return `<div class="gp-page">
			${header}
			<div class="gp-title">
				<div class="gp-title-text">
					<div class="gp-name">${escape(this.title)}</div>
					<div class="gp-sub">${escape([dates, filters].filter(Boolean).join(" · "))}</div>
				</div>
				<div class="gp-meta">${escape(printed)}<br>${escape(page_no)}</div>
			</div>
			<div class="gp-scale">${name_head}<div class="gp-dates" style="left: ${mm(name_width)}">${
			scale.html
		}</div></div>
			<div class="gp-body">
				<div class="gp-shade" style="left: ${mm(name_width)}; width: ${mm(scale.width)}">${
			scale.shade
		}</div>
				${p.rows.map((row) => this.row_html(p, row)).join("")}
			</div>
			${legend}
			${footer}
		</div>`;
	}

	cell(text, width, right = false) {
		const align = right ? " gp-right" : "";
		return `<span class="gp-cell${align}" style="width: ${mm(width)}">${escape(text)}</span>`;
	}

	/** Left from the page's first date, in mm. */
	x(p, date) {
		return moment(date).diff(moment(p.from), "days", true) * this.layout.day;
	}

	/** Months, days or weeks, and the days off and the Today line under the rows. */
	scale(p) {
		const { day } = this.layout;
		const count = frappe.datetime.get_day_diff(p.to, p.from) + 1;
		const days = Array.from({ length: count }, (_, i) => moment(p.from).add(i, "days"));
		const width = count * day;
		const month_format = day * 30 < 8 ? "YYYY" : day * 30 < 18 ? "MMM" : "MMMM YYYY";
		const firsts = days.filter((d, i) =>
			month_format === "YYYY" ? i === 0 || d.dayOfYear() === 1 : i === 0 || d.date() === 1
		);
		const step = day >= 3.5 ? 1 : day * 7 >= 7 ? 7 : 0;
		const ticks = step ? days.filter((d) => step === 1 || d.day() === 1) : [];
		const at = (d) => mm(this.x(p, d));
		// short month names say their year at the first one and at January
		const label = (d, i) =>
			d.format(
				month_format === "MMM" && (i === 0 || d.month() === 0) ? "MMM YYYY" : month_format
			);
		// a month's name that would run into the next one is left out
		const labels = firsts.filter((d, i) => {
			const next = firsts[i + 1];
			return !next || this.x(p, next) - this.x(p, d) >= label(d, i).length * 1.4;
		});
		let html = labels
			.map(
				(d) =>
					`<span class="gp-month" style="left: ${at(d)}">${escape(
						label(d, firsts.indexOf(d))
					)}</span>`
			)
			.join("");
		html += ticks
			.map(
				(d) =>
					`<span class="gp-tick" style="left: ${at(d)}; width: ${mm(
						Math.max(day, 3)
					)}">${d.date()}</span>`
			)
			.join("");
		let shade =
			day >= 1.5
				? days
						.filter((d) => this.timeline.is_off(d))
						.map(
							(d) =>
								`<span class="gp-off" style="left: ${at(d)}; width: ${mm(
									day
								)}"></span>`
						)
						.join("")
				: "";
		if (this.layout.values.today_line) {
			const now = this.view.datetime
				? frappe.datetime.now_datetime()
				: frappe.datetime.get_today();
			const x = this.x(p, now) + (this.view.datetime ? 0 : day / 2);
			if (x >= 0 && x <= width)
				shade += `<span class="gp-today" style="left: ${mm(x)}"></span>`;
		}
		return { html, shade, width };
	}

	row_html(p, row) {
		if (row.type === "group") {
			return `<div class="gp-row gp-group">${escape(row.label)}</div>`;
		}
		const { task } = row;
		const { names, columns, name_width } = this.layout;
		const cells = name_width
			? `<div class="gp-names">${names ? this.cell(task.name, NAME) : ""}${columns
					.map((c) => this.cell(c.value(task), c.width, c.right))
					.join("")}</div>`
			: "";
		return `<div class="gp-row">${cells}<div class="gp-lane" style="left: ${mm(
			name_width
		)}">${this.bar_html(p, task)}</div></div>`;
	}

	bar_html(p, task) {
		const { day } = this.layout;
		const day_of = (date) => date.slice(0, 10);
		const start = task.start;
		const end = task.bad_dates ? task.start : task.end;
		if (day_of(end) < p.from) {
			const text = `‹ ${this.timeline.format_days(end, end)}`;
			return `<span class="gp-edge">${escape(text)}</span>`;
		}
		if (day_of(start) > p.to) {
			const text = `${this.timeline.format_days(start, start)} ›`;
			return `<span class="gp-edge gp-edge-right">${escape(text)}</span>`;
		}
		const width = this.scale_width(p);
		const by_time = this.view.datetime;
		const from = by_time ? start : day_of(start);
		const left = Math.max(0, this.x(p, from));
		const [fill, line, solid] = this.colors(task);
		let html;
		let bar;
		if (task.point) {
			const x = this.x(p, from) + (by_time ? 0 : day / 2);
			bar = { start: x, end: x, gap: 2.7 };
			html = `<svg class="gp-point" style="left: ${mm(
				x - 1.5
			)}" viewBox="0 0 10 10"><path d="M5 0 10 5 5 10 0 5Z" fill="${solid}"/></svg>`;
		} else {
			const right = Math.min(width, by_time ? this.x(p, end) : this.x(p, day_of(end)) + day);
			const size = Math.max(1.2, right - left);
			bar = { start: left, end: left + size, gap: 1.2 };
			const progress = Math.min(100, Math.max(0, flt(task.progress)));
			html = `<span class="gp-bar" style="left: ${mm(left)}; width: ${mm(
				size
			)}; background: ${fill}; border-color: ${line}">${
				progress
					? `<span class="gp-progress" style="width: ${progress}%; background: ${line}"></span>`
					: ""
			}</span>`;
		}
		return html + this.label_html(task, bar);
	}

	scale_width(p) {
		return (frappe.datetime.get_day_diff(p.to, p.from) + 1) * this.layout.day;
	}

	/** The name beside a bar: after it, or before it when it would run off the page. */
	label_html(task, { start, end, gap }) {
		const late = task.late_days > 0;
		const late_text = late ? __("{0}d late", [task.late_days]) : "";
		const text = this.layout.names ? late_text : task.name;
		if (!text) return "";
		const { chart } = this.layout;
		const after = chart - end - gap;
		const css = late ? "gp-label gp-late" : "gp-label";
		if (String(text).length * CHAR_MM <= after || start - gap < after) {
			return `<span class="${css}" style="left: ${mm(end + gap)}; max-width: ${mm(
				Math.max(0, after)
			)}">${escape(text)}</span>`;
		}
		return `<span class="${css} gp-right" style="right: ${mm(
			chart - start + gap
		)}; max-width: ${mm(start - gap)}">${escape(text)}</span>`;
	}

	/** Fill, border and solid colours: the row's own colour, else its status colour. */
	custom_color(task) {
		return task.custom_class?.startsWith("color-") && `#${task.custom_class.slice(6)}`;
	}

	colors(task) {
		const custom = this.custom_color(task);
		if (custom) return [`color-mix(in srgb, ${custom} 20%, white)`, custom, custom];
		if (task.state === "draft") {
			return ["var(--surface-gray-1)", "var(--outline-gray-4)", "var(--surface-gray-4)"];
		}
		return [
			`var(--surface-${task.tone}-2)`,
			`var(--outline-${task.tone}-2)`,
			`var(--surface-${task.tone}-7)`,
		];
	}

	legend_html(bottom) {
		const shown = new Map();
		for (const row of this.layout.rows) {
			if (row.type === "task" && !this.custom_color(row.task)) {
				shown.set(row.task.state, row.task);
			}
		}
		const items = Object.keys(STATES)
			.filter((state) => shown.has(state))
			.map((state) => {
				const [fill, line] = this.colors(shown.get(state));
				const edge = state === "draft" ? "dashed" : "solid";
				return `<span class="gp-key"><span class="gp-swatch" style="background: ${fill}; border: 1px ${edge} ${line}"></span>${escape(
					STATES[state].label
				)}</span>`;
			})
			.join("");
		if (!items) return "";
		return `<div class="gp-legend" style="bottom: ${mm(MARGIN + bottom)}">${items}</div>`;
	}

	css(page) {
		return `
		@page { size: ${mm(page.w)} ${mm(page.h)}; margin: 0; }
		.print-format { margin-top: 0; margin-bottom: 0; margin-left: 0; margin-right: 0; }
		.print-format-gutter .print-format { padding: 0; max-width: none; min-height: 0; border-radius: 0; background: none; color: #000; font-size: 7pt; }
		@media screen {
			.print-format-gutter { background: var(--surface-gray-2); }
			.gp-page { margin: 0 auto 16px; box-shadow: 0 1px 4px rgba(0, 0, 0, 0.15); }
		}
		.gp-page { position: relative; box-sizing: border-box; width: ${mm(page.w)}; height: ${mm(
			page.h - 0.5
		)}; padding: ${MARGIN}mm; overflow: hidden; background: #fff; page-break-after: always; break-after: page; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
		.gp-page:last-child { page-break-after: auto; break-after: auto; }
		.gp-head { margin-bottom: ${GAP}mm; }
		.gp-foot { position: absolute; left: ${MARGIN}mm; right: ${MARGIN}mm; bottom: ${MARGIN}mm; }
		.gp-title { position: relative; height: ${HEADER}mm; }
		.gp-title-text { position: absolute; left: 0; right: 40mm; top: 0; }
		.gp-name { font-size: 11pt; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
		.gp-sub, .gp-meta { font-size: 7pt; color: #666; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
		.gp-meta { position: absolute; right: 0; top: 0; text-align: right; }
		.gp-scale { position: relative; height: ${SCALE}mm; border-bottom: 0.2mm solid #ddd; }
		.gp-scale .gp-names { position: absolute; left: 0; bottom: 0; height: ${SCALE}mm; line-height: ${
			SCALE + 4
		}mm; font-size: 6pt; font-weight: 500; color: #555; }
		.gp-dates { position: absolute; top: 0; right: 0; bottom: 0; }
		.gp-month { position: absolute; top: 0; font-size: 6.5pt; font-weight: 500; white-space: nowrap; }
		.gp-tick { position: absolute; bottom: 0.5mm; font-size: 5.5pt; color: #777; text-align: center; }
		.gp-body { position: relative; }
		.gp-shade { position: absolute; top: 0; bottom: 0; }
		.gp-off { position: absolute; top: 0; bottom: 0; background: #f4f4f4; }
		.gp-today { position: absolute; top: 0; bottom: 0; width: 0.3mm; background: #d33; }
		.gp-row { position: relative; height: ${ROW}mm; line-height: ${ROW}mm; border-bottom: 0.2mm solid #eee; }
		.gp-group { padding: 0 1.5mm; background: #f3f3f3; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
		.gp-names { position: absolute; left: 0; top: 0; bottom: 0; border-right: 0.2mm solid #ddd; white-space: nowrap; font-size: 6.5pt; }
		.gp-cell { display: inline-block; box-sizing: border-box; padding: 0 1mm; vertical-align: top; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
		.gp-row .gp-cell + .gp-cell { font-size: 6pt; color: #444; }
		.gp-right { text-align: right; }
		.gp-lane { position: absolute; top: 0; right: 0; bottom: 0; }
		.gp-bar { position: absolute; top: 1.2mm; height: 3.6mm; box-sizing: border-box; overflow: hidden; border: 0.25mm solid; border-radius: 0.8mm; }
		.gp-progress { display: block; height: 100%; opacity: 0.5; }
		.gp-point { position: absolute; top: 1.8mm; width: 3mm; height: 3mm; }
		.gp-label, .gp-edge { position: absolute; top: 0; font-size: 5.5pt; color: #444; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
		.gp-late { color: #c33; }
		.gp-edge { left: 1mm; color: #888; }
		.gp-edge-right { left: auto; right: 1mm; }
		.gp-legend { position: absolute; left: ${MARGIN}mm; right: ${MARGIN}mm; font-size: 6pt; white-space: nowrap; overflow: hidden; }
		.gp-key { display: inline-block; margin-right: 3mm; }
		.gp-swatch { display: inline-block; width: 4mm; height: 2.4mm; margin-right: 1mm; vertical-align: middle; box-sizing: border-box; border: 0.25mm solid; border-radius: 0.5mm; }
		.gantt-print-more { text-align: center; color: #666; font-size: 10pt; }
		`;
	}

	html() {
		return this.document(this.pages_html(this.layout.pages));
	}

	get file_name() {
		return `${this.title} ${frappe.datetime.get_today()}.pdf`;
	}

	print() {
		const { page, pages } = this.layout;
		frappe.render_grid({
			title: this.title,
			content: `<style>${this.css(page)}</style>${this.pages_html(pages)}`,
			print_settings: {},
			columns: [],
			landscape: page.w > page.h,
		});
	}

	download() {
		const { page } = this.layout;
		frappe.render_pdf(this.html(), {
			orientation: page.w > page.h ? "Landscape" : "Portrait",
			report_name: this.file_name,
		});
		this.dialog.hide();
	}
};
