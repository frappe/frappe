// Board data provider. Custom providers implement the same methods:
// loadBoard, loadColumnPage, moveCard, moveCards, moveColumnOrder, onRemoteUpdate.
const KANBAN_METHOD = "frappe.desk.doctype.kanban_board.kanban_board";

export class FrappeDataProvider {
	constructor(config) {
		this.config = config;
	}

	setFilters(filters) {
		if (!this.config.reportview_args) this.config.reportview_args = {};
		this.config.reportview_args.filters = JSON.stringify(filters || []);
	}

	call(method, args) {
		return frappe.call({
			method: `${KANBAN_METHOD}.${method}`,
			args: {
				board_name: this.config.board_name,
				...this.config.reportview_args,
				...args,
			},
		});
	}

	expandCards(compressed) {
		if (!compressed || !compressed.keys) return [];
		if (compressed.user_info) {
			frappe.update_user_info(compressed.user_info);
		}
		return frappe.utils.dict(compressed.keys, compressed.values);
	}

	async fetchMissingUserInfo(cards) {
		const meta = frappe.get_meta(this.config.doctype);
		if (!meta || !cards || !cards.length) return;
		const known = frappe.boot.user_info || {};
		const user_fields = meta.fields
			.filter((df) => df.fieldtype === "Link" && df.options === "User")
			.map((df) => df.fieldname)
			.concat("owner", "modified_by");

		const missing = new Set();
		for (const card of cards) {
			for (const fieldname of user_fields) {
				const user = card[fieldname];
				if (user && !known[user]) missing.add(user);
			}
		}
		if (!missing.size) return;

		const info =
			(await frappe.xcall(
				"frappe.desk.form.load.get_user_info_for_viewers",
				{
					users: [...missing],
				},
				"QUERY"
			)) || {};
		// cache unknown ids as themselves so they are not fetched again
		missing.forEach((user) => {
			if (!info[user]) info[user] = { fullname: user, name: user, email: user };
		});
		frappe.update_user_info(info);
	}

	async getBoardColumns() {
		const board = await frappe.db.get_doc("Kanban Board", this.config.board_name);
		return (board && board.columns) || [];
	}

	async loadBoard() {
		const [boardColumns, response] = await Promise.all([
			this.getBoardColumns(),
			this.call("get_kanban_board_data", {}),
		]);

		const raw = (response && response.message && response.message.columns) || {};
		const columns = [];
		const cards = {};

		for (const col of boardColumns) {
			if (col.status === "Archived") continue;
			const id = col.column_name;
			const bucket = raw[id] || { total: 0, cards: undefined };

			columns.push({
				id,
				title: id,
				color: col.indicator || "gray",
				status: col.status || "Active",
				total: bucket.total || 0,
			});
			cards[id] = this.expandCards(bucket.cards);
		}

		await this.fetchMissingUserInfo(Object.values(cards).flat());

		return { columns, cards };
	}

	async loadColumnPage(columnId, start, pageLength) {
		const response = await this.call("get_kanban_column_page", {
			column_name: columnId,
			kanban_start: start,
			kanban_page_length: pageLength,
		});
		const message = (response && response.message) || {};
		const cards = this.expandCards(message.cards);
		await this.fetchMissingUserInfo(cards);
		return { total: message.total || 0, cards };
	}

	// Returns the column the server saved, which may differ from toColumn.
	async moveCard(input) {
		const { message } = await frappe.db.set_value(
			this.config.doctype,
			input.cardId,
			this.config.field_name,
			input.toColumn
		);
		return message && message[this.config.field_name];
	}

	// Returns {failed: names not moved, saved: {name: saved column}}.
	async moveCards(cardIds, toColumn) {
		const failed = [];
		const done = [];
		// v2 runs a batch above 20 as a background job, whose result cannot be read back here
		for (let i = 0; i < cardIds.length; i += 20) {
			const names = cardIds.slice(i, i + 20);
			const r = await frappe.call({
				url: `/api/v2/document/${encodeURIComponent(this.config.doctype)}/bulk_update`,
				type: "POST",
				api_version: "v2",
				json: true,
				args: {
					docs: names.map((name) => ({ name, [this.config.field_name]: toColumn })),
				},
			});
			if (r.data.job_id) continue;
			failed.push(...r.data.failed.map((f) => f.name));
			done.push(...names);
		}
		if (!done.length) return { failed, saved: {} };
		const rows = await frappe.db.get_list(this.config.doctype, {
			filters: { name: ["in", done] },
			fields: ["name", this.config.field_name],
			limit: done.length,
		});
		const saved = Object.fromEntries(rows.map((d) => [d.name, d[this.config.field_name]]));
		return { failed, saved };
	}

	// Saves the column order.
	async moveColumnOrder(columnIds) {
		await this.call("update_column_order", {
			order: JSON.stringify(columnIds || []),
		});
	}

	// Calls cb(name) when a document of this doctype changes; returns an unsubscribe function.
	onRemoteUpdate(cb) {
		const doctype = this.config.doctype;
		frappe.realtime.doctype_subscribe(doctype);
		const handler = (data) => {
			if (data && data.doctype === doctype) cb(data.name);
		};
		frappe.realtime.on("list_update", handler);
		return () => {
			frappe.realtime.off("list_update", handler);
			frappe.realtime.doctype_unsubscribe(doctype);
		};
	}
}
