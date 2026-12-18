// Adds a switch to the connections of a form, to show them as a list or as a map.
// See frappe/desk/connections_map.py for which documents are on the map.

const CARD_WIDTH = 210;
const CARD_HEIGHT = 136;
const COLUMN_GAP = 70;
const ROW_GAP = 28;
const HEADER_HEIGHT = 48;
const PADDING = 24;
const MIN_ZOOM = 0.25;
const MAX_ZOOM = 1.5;
const READABLE_ZOOM = 0.7;
const MIN_HEIGHT = 260;
const MAX_HEIGHT_RATIO = 0.65; // of the window
const DRAG_THRESHOLD = 4;

frappe.ui.form.ConnectionsMap = class ConnectionsMap {
	constructor(frm, $list) {
		this.frm = frm;
		this.$list = $list;
		this.make();
		this.set_view(localStorage.getItem(this.get_storage_key()) || "list");
	}

	make() {
		this.$wrapper = $(`
			<div class="connections-map">
				<div class="connections-map-toolbar">
					<span class="connections-map-notice text-muted small"></span>
					<label class="connections-map-cancelled connections-map-only">
						<input type="checkbox">
						<span>${__("Show Cancelled")}</span>
					</label>
					<div class="connections-map-zoom connections-map-only">
						${this.get_zoom_button("out", "zoom-out", __("Zoom Out"))}
						${this.get_zoom_button("fit", "maximize", __("Fit to Screen"))}
						${this.get_zoom_button("in", "zoom-in", __("Zoom In"))}
					</div>
				</div>
				<div class="connections-map-viewport connections-map-only">
					<!-- inline, as the stylesheet is mirrored for right-to-left languages -->
					<div class="connections-map-canvas" style="left: 0; transform-origin: 0 0;"></div>
				</div>
			</div>
		`).insertBefore(this.$list);

		this.$notice = this.$wrapper.find(".connections-map-notice");
		this.$viewport = this.$wrapper.find(".connections-map-viewport");
		this.$canvas = this.$wrapper.find(".connections-map-canvas");
		this.$show_cancelled = this.$wrapper.find(".connections-map-cancelled input");

		this.$show_cancelled.on("change", () => this.load());
		this.switch = new frappe.ui.TabButtons({
			label: __("View"),
			options: [
				{ label: __("List"), value: "list", icon_left: "list" },
				{ label: __("Map"), value: "map", icon_left: "waypoints" },
			],
			on_change: (view) => {
				localStorage.setItem(this.get_storage_key(), view);
				this.set_view(view);
			},
		});
		this.$wrapper.find(".connections-map-toolbar").prepend(this.switch.$el);
		this.$wrapper.find("[data-zoom]").on("click", (e) => {
			const action = e.currentTarget.dataset.zoom;
			if (action === "fit") this.fit();
			else this.zoom_by(action === "in" ? 1.25 : 0.8);
		});
		this.setup_pan_and_zoom();
		this.setup_highlight();
		this.setup_navigation();
		this.setup_resize();
	}

	// Per doctype, as some show their connections above the fields instead of in a tab.
	get_storage_key() {
		return `connections-view:${this.frm.doctype}`;
	}

	set_view(view) {
		this.view = view;
		this.switch.set_value(view, { silent: true });
		const is_map = view === "map";
		this.$wrapper.find(".connections-map-only").toggleClass("hidden", !is_map);
		this.$notice.toggleClass("hidden", !is_map);
		this.$list.toggleClass("hidden", is_map);
	}

	// Called whenever the form is refreshed, also for another document of the same doctype.
	refresh() {
		if (this.name !== this.frm.doc.name) {
			this.name = this.frm.doc.name;
			this.request = null;
			this.map = null;
			this.$canvas.empty();
			this.$notice.text("");
		}
		this.is_stale = true;
		this.load_if_visible();
	}

	load_if_visible() {
		if (this.is_stale && this.$viewport.get(0).clientWidth) this.load();
	}

	// Sizes can only be measured once the map is visible, which its tab might not be.
	setup_resize() {
		let width = 0;
		new ResizeObserver(() => {
			const { clientWidth } = this.$viewport.get(0);
			if (clientWidth === width) return;
			width = clientWidth;
			if (!width) return;
			if (this.is_stale) this.load();
			else this.show_origin();
		}).observe(this.$viewport.get(0));
	}

	get_zoom_button(action, icon, label) {
		return frappe.ui.button.html({ icon, title: label, attrs: { "data-zoom": action } });
	}

	async load() {
		// a slow response must not overwrite the one for a later toggle
		const request = (this.request = {});
		this.is_stale = false;
		this.$notice.text(__("Loading..."));

		let map;
		try {
			const { message } = await frappe.call({
				method: "frappe.desk.connections_map.get_connections_map",
				type: "GET",
				args: {
					doctype: this.frm.doctype,
					name: this.name,
					include_cancelled: this.$show_cancelled.prop("checked") ? 1 : 0,
				},
			});
			map = message;
		} catch {
			if (request === this.request)
				this.$notice.text(__("Could not load the connected documents"));
			return;
		}
		if (request !== this.request) return;

		this.map = map;
		this.render();
		this.show_origin();
	}

	render() {
		this.$notice.text(this.get_notice());
		this.set_layout();
		this.$canvas.css({ width: this.width, height: this.height });
		this.$canvas.html(
			this.get_links_html() +
				this.map.doctypes
					.map((doctype, column) => this.get_header_html(doctype, column))
					.join("") +
				this.map.documents.map((doc, index) => this.get_card_html(doc, index)).join("")
		);
	}

	get_notice() {
		if (this.map.truncated) {
			return __("Too many connected documents. Only the closest {0} are shown.", [
				this.map.documents.length,
			]);
		}
		return this.map.documents.length === 1 ? __("No connected documents found") : "";
	}

	// --- layout ---

	set_layout() {
		const { doctypes, documents, links } = this.map;
		const neighbours = documents.map(() => []);
		for (const [source, target] of links) {
			neighbours[source].push(target);
			neighbours[target].push(source);
		}

		this.columns = doctypes.map(() => []);
		documents.forEach((doc, index) => {
			const column = doctypes.indexOf(doc.doctype);
			this.columns[column].push(index);
		});

		// Place each card level with the documents it was made from, or as close below as fits.
		this.positions = [];
		this.columns.forEach((indexes, column) => {
			const desired_top = (index) => {
				const tops = neighbours[index]
					.filter((neighbour) => this.positions[neighbour])
					.map((neighbour) => this.positions[neighbour].top);
				return tops.length ? Math.min(...tops) : HEADER_HEIGHT + PADDING;
			};
			const cards = indexes.map((index) => ({ index, top: desired_top(index) }));
			cards.sort((a, b) => a.top - b.top || a.index - b.index);

			let next_top = HEADER_HEIGHT + PADDING;
			for (const { index, top } of cards) {
				const card_top = Math.max(top, next_top);
				this.positions[index] = { column, top: card_top, left: this.get_left(column) };
				next_top = card_top + CARD_HEIGHT + ROW_GAP;
			}
		});

		this.width = this.get_left(doctypes.length) - COLUMN_GAP + PADDING;
		this.height = Math.max(...this.positions.map(({ top }) => top)) + CARD_HEIGHT + PADDING;
	}

	get_left(column) {
		return PADDING + column * (CARD_WIDTH + COLUMN_GAP);
	}

	get_link_path(source, target) {
		const from = this.positions[source];
		const to = this.positions[target];
		const from_y = from.top + CARD_HEIGHT / 2;
		const to_y = to.top + CARD_HEIGHT / 2;

		if (from.column === to.column) {
			const x = from.left + CARD_WIDTH;
			const bend = x + COLUMN_GAP * 0.6;
			return `M${x},${from_y} C${bend},${from_y} ${bend},${to_y} ${x},${to_y}`;
		}

		// Documents can also be made in reverse order, like a delivery note from an invoice.
		const step = from.column < to.column ? 1 : -1;
		const exit = step > 0 ? CARD_WIDTH : 0;
		const entry = CARD_WIDTH - exit;

		let x = from.left + exit;
		let y = from_y;
		let path = `M${x},${y}`;
		const curve_to = (next_x, next_y) => {
			const middle = (x + next_x) / 2;
			path += ` C${middle},${y} ${middle},${next_y} ${next_x},${next_y}`;
			[x, y] = [next_x, next_y];
		};

		const crossed = [];
		for (let column = from.column + step; column !== to.column; column += step)
			crossed.push(column);
		const lane = this.get_lane(crossed, source, to_y);
		for (const column of crossed) {
			const left = this.get_left(column);
			curve_to(left + entry, lane);
			x = left + exit;
			path += ` L${x},${y}`;
		}
		curve_to(to.left + entry, to_y);
		return path;
	}

	// The height closest to `y` where a line can cross the columns without running behind a card.
	get_lane(columns, source, y) {
		const tops = columns.flatMap((column) =>
			this.columns[column].map((index) => this.positions[index].top)
		);
		const is_free = (value) =>
			tops.every((top) => value < top - 4 || value > top + CARD_HEIGHT + 4);
		if (is_free(y)) return y;

		// keep the lines of different documents apart
		const offset = ((source % 3) - 1) * 7;
		return tops
			.flatMap((top) => [top - ROW_GAP / 2, top + CARD_HEIGHT + ROW_GAP / 2])
			.map((value) => value + offset)
			.filter(is_free)
			.reduce((best, value) => (Math.abs(value - y) < Math.abs(best - y) ? value : best));
	}

	// --- markup ---

	get_links_html() {
		// forms of other doctypes stay in the page, each with its own map
		const marker = `connections-map-arrow-${frappe.scrub(this.frm.doctype, "-")}`;
		const paths = this.map.links
			.map(
				([source, target]) =>
					`<path d="${this.get_link_path(source, target)}" data-source="${source}"
						data-target="${target}" marker-end="url(#${marker})"></path>`
			)
			.join("");
		return `
			<svg class="connections-map-links" style="left: 0;" width="${this.width}" height="${this.height}" aria-hidden="true">
				<defs>
					<marker id="${marker}" viewBox="0 0 8 8" refX="8" refY="4"
						markerWidth="9" markerHeight="9" markerUnits="userSpaceOnUse" orient="auto">
						<path d="M0,0 L8,4 L0,8 z"></path>
					</marker>
				</defs>
				${paths}
			</svg>`;
	}

	get_header_html(doctype, column) {
		const count = this.columns[column].length;
		const label = frappe.utils.escape_html(__(doctype));
		return `
			<a class="connections-map-header" href="/desk/${frappe.router.slug(doctype)}"
				data-column="${column}" title="${__("Open in List View")}"
				style="left: ${this.get_left(column)}px; width: ${CARD_WIDTH}px;">
				${label}${count > 1 ? ` (${count})` : ""}
			</a>`;
	}

	get_card_html(doc, index) {
		const { left, top } = this.positions[index];
		const escape = frappe.utils.escape_html;
		const classes = ["connections-map-card"];
		if (index === this.map.origin) classes.push("is-origin");
		if (doc.docstatus === 2) classes.push("is-cancelled");

		const title = doc.title ? escape(__(doc.title)) : "";
		const amount = doc.amount == null ? "" : format_currency(doc.amount, doc.currency);
		return `
			<a class="${classes.join(" ")}" data-index="${index}" draggable="false"
				href="${frappe.utils.get_form_link(doc.doctype, doc.name)}"
				${index === this.map.origin ? 'aria-current="true"' : ""}
				style="left: ${left}px; top: ${top}px; width: ${CARD_WIDTH}px; height: ${CARD_HEIGHT}px;">
				<span class="connections-map-name" title="${escape(doc.name)}">${escape(doc.name)}</span>
				<span class="connections-map-title" title="${title}">${title}</span>
				${this.get_status_html(doc)}
				<span class="connections-map-amount">${amount}</span>
				<span class="connections-map-date">${
					doc.date ? frappe.datetime.str_to_user(doc.date, false, true) : ""
				}</span>
			</a>`;
	}

	get_status_html({ status, docstatus }) {
		if (!status) return "";
		let theme = { 0: "red", 2: "gray" }[docstatus];
		if (docstatus !== 2 && status !== "Draft") {
			theme = frappe.utils.guess_colour(status);
			if (theme === "gray") theme = "blue";
		}
		return frappe.ui.badge.html({ label: __(status), theme });
	}

	// --- interaction ---

	setup_navigation() {
		this.$canvas.on("click", "a", (e) => {
			// leave opening in a new tab to the browser
			if (e.ctrlKey || e.metaKey || e.shiftKey) return;
			e.preventDefault();

			const { index, column } = e.currentTarget.dataset;
			if (index !== undefined) {
				const doc = this.map.documents[index];
				frappe.set_route("Form", doc.doctype, doc.name);
			} else {
				const names = this.columns[column].map((i) => this.map.documents[i].name);
				frappe.set_route("List", this.map.doctypes[column], { name: ["in", names] });
			}
		});
	}

	setup_highlight() {
		this.$canvas.on("mouseenter focusin", ".connections-map-card", (e) => {
			const { index } = e.currentTarget.dataset;
			this.$canvas
				.find(`path[data-source="${index}"], path[data-target="${index}"]`)
				.addClass("is-active");
		});
		this.$canvas.on("mouseleave focusout", ".connections-map-card", () =>
			this.$canvas.find("path.is-active").removeClass("is-active")
		);
	}

	setup_pan_and_zoom() {
		const viewport = this.$viewport.get(0);
		let drag = null;
		let dragged = false;

		viewport.addEventListener("pointerdown", (e) => {
			dragged = false;
			if (e.button === 0) drag = { id: e.pointerId, x: e.clientX, y: e.clientY };
		});
		viewport.addEventListener("pointermove", (e) => {
			if (!drag || e.pointerId !== drag.id) return;
			const [dx, dy] = [e.clientX - drag.x, e.clientY - drag.y];
			if (!dragged) {
				if (Math.hypot(dx, dy) < DRAG_THRESHOLD) return;
				dragged = true;
				// capturing earlier would turn clicks on cards into clicks on the viewport
				viewport.setPointerCapture(e.pointerId);
			}
			drag.x = e.clientX;
			drag.y = e.clientY;
			this.move_to(this.x + dx, this.y + dy);
		});
		for (const event of ["pointerup", "pointercancel"]) {
			viewport.addEventListener(event, () => (drag = null));
		}
		viewport.addEventListener("dragstart", (e) => e.preventDefault());
		viewport.addEventListener(
			"click",
			(e) => {
				// clicks from the keyboard have no detail, and never end a drag
				if (!dragged || !e.detail) return;
				e.preventDefault();
				e.stopPropagation();
			},
			true
		);

		viewport.addEventListener(
			"wheel",
			(e) => {
				if (!this.map) return;
				// trackpad pinches are reported as ctrl + wheel
				if (e.ctrlKey || e.metaKey) {
					e.preventDefault();
					const { left, top } = viewport.getBoundingClientRect();
					this.zoom_by(Math.exp(-e.deltaY / 200), e.clientX - left, e.clientY - top);
				} else if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
					e.preventDefault();
					this.move_to(this.x - e.deltaX, this.y);
				} else {
					// scroll the page once the end of the map is reached
					const bottom = viewport.clientHeight - this.height * this.zoom;
					const y =
						e.deltaY > 0
							? Math.max(this.y - e.deltaY, Math.min(bottom, this.y))
							: Math.min(this.y - e.deltaY, Math.max(0, this.y));
					if (y === this.y) return;
					e.preventDefault();
					this.move_to(this.x, y);
				}
			},
			{ passive: false }
		);

		// the browser scrolls a focused card into view, which would add to the pan offset
		viewport.addEventListener("focusin", (e) => {
			viewport.scrollTo(0, 0);
			const { index } = e.target.dataset;
			if (index !== undefined && e.target.matches(":focus-visible")) this.reveal(index);
		});
	}

	fit() {
		const { clientWidth } = this.$viewport.get(0);
		if (!this.map || !clientWidth) return;

		this.zoom = Math.max(this.get_fitting_zoom(), MIN_ZOOM);
		this.set_viewport_height();
		this.move_to(Math.max((clientWidth - this.width * this.zoom) / 2, 0), 0);
	}

	// The whole map if that is readable, otherwise the part around the document of the form.
	show_origin() {
		this.fit();
		if (!this.map || !this.zoom || this.zoom >= READABLE_ZOOM) return;

		this.zoom = READABLE_ZOOM;
		this.set_viewport_height();
		const { clientWidth } = this.$viewport.get(0);
		const { left } = this.positions[this.map.origin];
		const centered = clientWidth / 2 - (left + CARD_WIDTH / 2) * this.zoom;
		this.move_to(Math.min(Math.max(centered, clientWidth - this.width * this.zoom), 0), 0);
		this.reveal(this.map.origin);
	}

	get_fitting_zoom() {
		const { clientWidth } = this.$viewport.get(0);
		return Math.min(clientWidth / this.width, this.get_max_height() / this.height, 1);
	}

	get_max_height() {
		return Math.max(window.innerHeight * MAX_HEIGHT_RATIO, MIN_HEIGHT);
	}

	set_viewport_height() {
		const height = Math.max(this.height * this.zoom, MIN_HEIGHT);
		this.$viewport.height(Math.ceil(Math.min(height, this.get_max_height())));
	}

	// Zooms around the given point of the viewport, or its center.
	zoom_by(factor, x, y) {
		if (!this.map) return;
		const { clientWidth, clientHeight } = this.$viewport.get(0);
		x ??= clientWidth / 2;
		y ??= clientHeight / 2;

		const zoom = Math.min(Math.max(this.zoom * factor, MIN_ZOOM), MAX_ZOOM);
		const ratio = zoom / this.zoom;
		this.zoom = zoom;
		this.move_to(x - (x - this.x) * ratio, y - (y - this.y) * ratio);
	}

	// Pans to center the card, in the directions it is not fully visible in.
	reveal(index) {
		const { clientWidth, clientHeight } = this.$viewport.get(0);
		const { left, top } = this.positions[index];
		const get_offset = (offset, start, size, available) => {
			const position = offset + start * this.zoom;
			const scaled_size = size * this.zoom;
			if (position >= 0 && position + scaled_size <= available) return offset;
			return (available - scaled_size) / 2 - start * this.zoom;
		};
		this.move_to(
			get_offset(this.x, left, CARD_WIDTH, clientWidth),
			get_offset(this.y, top, CARD_HEIGHT, clientHeight)
		);
	}

	move_to(x, y) {
		if (!this.map) return;
		// keep part of the map within reach
		const margin = 80;
		const { clientWidth, clientHeight } = this.$viewport.get(0);
		this.x = Math.min(Math.max(x, margin - this.width * this.zoom), clientWidth - margin);
		this.y = Math.min(Math.max(y, margin - this.height * this.zoom), clientHeight - margin);
		// let swipes scroll the page, unless they are needed to reach the rest of the map
		this.$viewport.toggleClass("is-taller", this.height * this.zoom > clientHeight + 1);
		this.$canvas.css("transform", `translate(${this.x}px, ${this.y}px) scale(${this.zoom})`);
	}
};
