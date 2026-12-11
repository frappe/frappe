// a field with listed options loads at most this many groups
const MAX_PAGE_LENGTH = 500;

/** The Gantt's groups: one level, with the number of rows in each. */
frappe.views.GanttGroups = class GanttGroups {
	constructor(view) {
		this.view = view;
		this.doctype = view.doctype;
	}

	get level() {
		return this.view.grouping.levels[0];
	}

	filter_of({ fieldname, value }) {
		// no assignee: empty, or a merge rename's "[]"; every assignee is a quoted id
		if (fieldname === "_assign" && value === "")
			return [this.doctype, fieldname, "not like", '%"%'];
		if (value === "") return [this.doctype, fieldname, "is", "not set"];
		return [this.doctype, fieldname, "=", value];
	}

	group_request(page_length) {
		const { fieldname, order } = this.level;
		const filters = [...this.view.get_filters_for_args()];
		const at_once = this.loads_at_once(fieldname);
		// a field with many values loads its groups page by page, and its empty group apart
		if (!at_once) filters.push([this.doctype, fieldname, "is", "set"]);
		const order_by = {
			"value-desc": `${fieldname} desc`,
			"count-desc": `count desc, ${fieldname} asc`,
		}[order];
		return {
			args: {
				doctype: this.doctype,
				fields: [fieldname, { COUNT: "*", as: "count" }],
				filters,
				group_by: fieldname,
				order_by: (!at_once && order_by) || `${fieldname} asc`,
				start: 0,
				// Assigned To needs every set of users; one more than a page tells whether there is a next one
				page_length:
					fieldname === "_assign" ? 0 : at_once ? MAX_PAGE_LENGTH : page_length + 1,
				with_link_titles: 1,
			},
		};
	}

	/** Groups sort by label only when all of them fit in `first_page`, so pages keep one order. */
	groups_of(rows, page_length, first_page = page_length) {
		const { fieldname } = this.level;
		if (fieldname === "_assign") return { items: this.assignee_groups(rows), has_more: false };

		const df = frappe.meta.get_docfield(this.doctype, fieldname);
		const link_doctype = df?.fieldtype === "Link" && df.options;
		let items = rows.map((row) => ({
			count: row.count,
			value: row[fieldname] ?? "",
			title: link_doctype && frappe.utils.get_link_title(link_doctype, row[fieldname]),
		}));
		if (!this.option_values(fieldname)) {
			const has_more = items.length > page_length;
			items = items.slice(0, page_length);
			// with every group on the first page, sort by the names shown rather than the IDs
			if (!has_more && items.length <= first_page && !this.rank()) {
				this.sort_by_label(items, fieldname);
			}
			return { items, has_more };
		}

		// NULL and "" are both no value
		const empty = items.filter((group) => group.value === "");
		items = items.filter((group) => group.value !== "");
		const merged = empty.length ? this.merge_groups(empty) : null;
		return { items: this.with_empty(this.sort_groups(items), merged), has_more: false };
	}

	/** A record assigned to many users counts in each user's group. */
	assignee_groups(rows) {
		const by_user = new Map();
		const empty = [];
		for (const row of rows) {
			const group = { count: row.count, value: "" };
			const users = JSON.parse(row._assign || "[]");
			if (!users.length) empty.push(group);
			for (const user of users) by_user.set(user, [...(by_user.get(user) || []), group]);
		}
		const items = [...by_user].map(([user, groups]) => ({
			...this.merge_groups(groups),
			value: user,
		}));
		const merged = empty.length ? this.merge_groups(empty) : null;
		return this.with_empty(this.sort_groups(items), merged);
	}

	merge_groups(groups) {
		return { value: "", count: groups.reduce((sum, group) => sum + group.count, 0) };
	}

	with_empty(groups, empty) {
		if (empty) groups.splice(this.empty_index(groups, empty, false), 0, empty);
		return groups;
	}

	empty_index(groups, empty, has_more) {
		const rank = this.rank();
		const index = rank ? groups.findIndex((group) => rank(group) < rank(empty)) : -1;
		return index !== -1 || has_more ? index : groups.length;
	}

	/** How "Most rows first" ranks a group; null for the value orders. */
	rank() {
		return this.level.order === "count-desc" ? (group) => group.count : null;
	}

	sort_groups(groups) {
		const { fieldname, order } = this.level;
		const options = this.option_values(fieldname);
		const position = (group) => {
			const index = options.indexOf(group.value);
			return index === -1 ? options.length : index;
		};
		const by_value = options
			? (a, b) => position(a) - position(b)
			: (a, b) =>
					frappe
						.user_info(a.value)
						.fullname.localeCompare(frappe.user_info(b.value).fullname);
		// a value the field no longer lists comes last, either way
		const listed = (group) => !options || options.includes(group.value);
		const rank = this.rank();
		if (rank) return groups.sort((a, b) => rank(b) - rank(a) || by_value(a, b));
		const direction = order === "value-desc" ? -1 : 1;
		return groups.sort((a, b) => listed(b) - listed(a) || direction * by_value(a, b));
	}

	sort_by_label(groups, fieldname) {
		const direction = this.level.order === "value-desc" ? -1 : 1;
		const label = (group) => String(this.label_text({ fieldname, ...group }));
		return groups.sort((a, b) => direction * label(a).localeCompare(label(b)));
	}

	option_values(fieldname) {
		const df = frappe.meta.get_docfield(this.doctype, fieldname);
		return frappe.views.GanttView.get_option_values(df);
	}

	loads_at_once(fieldname) {
		return fieldname === "_assign" || Boolean(this.option_values(fieldname));
	}

	label_html(node) {
		const { fieldname, value } = node;
		const escape = frappe.utils.escape_html;
		const text = this.label_text(node);
		if (value === "") {
			// "Not assigned" starts where the names after the avatars (xs, 16px) do
			const room = this.is_user_field(fieldname)
				? '<span class="size-4 shrink-0" aria-hidden="true"></span>'
				: "";
			return `${room}<span class="ellipsis text-ink-gray-6">${escape(text)}</span>`;
		}
		if (this.is_user_field(fieldname)) {
			return `${frappe.ui.avatar.html({
				label: text,
				image: frappe.user_info(value).image,
				size: "xs",
			})}<span class="ellipsis">${escape(text)}</span>`;
		}
		const df = frappe.meta.get_docfield(this.doctype, fieldname);
		if (df?.fieldtype === "Select") {
			return frappe.ui.badge.html({
				label: text,
				// a status group is coloured as its bars are
				theme: (fieldname === "status" && node.tone) || this.badge_theme(fieldname, value),
			});
		}
		return `<span class="ellipsis">${escape(text)}</span>`;
	}

	label_text({ fieldname, value, title }) {
		if (value === "") {
			return this.is_user_field(fieldname) && fieldname !== "owner"
				? __("Not assigned")
				: __("Not Set");
		}
		// a user the page doesn't know yet shows the name the response sent, else the id
		if (this.is_user_field(fieldname)) {
			return frappe.boot.user_info[value]?.fullname || title || value;
		}
		const df = frappe.meta.get_docfield(this.doctype, fieldname);
		// translated like a row's Select value, and a Link to a translated DocType
		const translated =
			df?.fieldtype === "Select" ||
			(df?.fieldtype === "Link" && frappe.boot.translated_doctypes?.includes(df.options));
		return translated ? __(title || value) : title || value;
	}

	is_user_field(fieldname) {
		const df = frappe.meta.get_docfield(this.doctype, fieldname);
		return ["owner", "_assign"].includes(fieldname) || df?.options === "User";
	}

	/** A status group takes its rows' Status badge colour; other values get one from their text. */
	badge_theme(fieldname, value) {
		if (fieldname === "status") {
			// a submittable document is Draft or Cancelled by its docstatus
			const docstatus = { Draft: 0, Cancelled: 2 }[value] ?? 1;
			const indicator = frappe.get_indicator(
				{ doctype: this.doctype, status: value, docstatus },
				this.doctype
			);
			if (indicator?.[0] === __(value, null, this.doctype)) return indicator[1];
		}
		return frappe.utils.guess_colour(value);
	}
};
