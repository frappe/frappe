/**
 * frappe.views.ImageViewSettings
 *
 * Per-user settings of the Image view: the card layout, cards per row for the compact layout,
 * and the lines shown on each card. A card line is edited as text with fields placed in it as
 * chips, so "Born {Date of Birth} in {City}" shows the literal text around the field values.
 */
frappe.provide("frappe.views");

frappe.views.ImageViewSettings = class ImageViewSettings {
	constructor({ image_view, on_save }) {
		this.image_view = image_view;
		this.doctype = image_view.doctype;
		this.meta = image_view.meta;
		this.on_save = on_save;
		this.carets = new WeakMap();
		this.edited_with_fields = new WeakSet();

		this.set_field_labels();
		this.make_dialog();
		this.render_lines();
		this.bind_events();
		this.update_field_options();
		this.dialog.show();
	}

	set_field_labels() {
		const title_field = this.meta.title_field || "name";
		const fields = this.meta.fields.filter(
			(df) =>
				frappe.model.is_value_type(df.fieldtype) &&
				!df.hidden &&
				df.fieldname !== title_field &&
				df.fieldname !== this.meta.image_field &&
				frappe.perm.has_perm(this.doctype, df.permlevel, "read")
		);

		// Fields with the same label are told apart by their fieldname.
		const label_count = {};
		fields.forEach((df) => {
			const label = __(df.label || df.fieldname, null, df.parent);
			label_count[label] = (label_count[label] || 0) + 1;
		});

		this.field_labels = {};
		fields.forEach((df) => {
			const label = __(df.label || df.fieldname, null, df.parent);
			this.field_labels[df.fieldname] =
				label_count[label] > 1 ? `${label} (${df.fieldname})` : label;
		});
		this.sorted_fields = Object.keys(this.field_labels).sort((a, b) =>
			this.field_labels[a].localeCompare(this.field_labels[b])
		);
	}

	make_dialog() {
		const settings = this.image_view.card_settings;
		this.dialog = new frappe.ui.Dialog({
			title: __("Image View Settings"),
			size: "large",
			fields: [
				{
					fieldname: "card_layout",
					fieldtype: "Select",
					label: __("Card Layout"),
					options: [
						{ value: "Grid", label: __("Grid") },
						{ value: "Compact", label: __("Compact") },
					],
					default: settings.layout,
					description: __(
						"Compact shows a small image beside the details, so more records fit on the screen."
					),
				},
				{ fieldtype: "Column Break" },
				{
					fieldname: "cards_per_row",
					fieldtype: "Select",
					label: __("Cards per Row"),
					options: ["2", "3", "4", "5", "6"],
					default: String(settings.cards_per_row),
					depends_on: "eval:doc.card_layout == 'Compact'",
				},
				{ fieldtype: "Section Break", label: __("Card Lines") },
				{ fieldname: "lines_html", fieldtype: "HTML" },
			],
			primary_action_label: __("Save"),
			primary_action: (values) => this.save(values),
			secondary_action_label: __("Reset to Default"),
			secondary_action: () => this.reset(),
		});

		this.$wrapper = this.dialog.fields_dict.lines_html.$wrapper;
		this.$wrapper.html(`
			<p class="text-muted small">
				${__(
					"Type text on a line and add fields where their values should appear. Drag fields or lines to reorder them."
				)}
			</p>
			<div class="image-view-settings-lines"></div>
			${this.field_select_html("add-line", __("+ Add Line"))}
		`);
	}

	field_select_html(action, label) {
		return `<select class="form-control input-xs image-view-settings-select"
			data-action="${action}" aria-label="${frappe.utils.escape_html(label)}">
			<option value="">${frappe.utils.escape_html(label)}</option>
		</select>`;
	}

	render_lines() {
		this.image_view.get_card_lines().forEach((line) => {
			const parts = line.filter((part) => !part.field || this.field_labels[part.field]);
			if (!parts.some((part) => part.field || part.text.trim())) return;

			const editor = this.add_line();
			parts.forEach((part) => {
				editor.append(part.field ? this.make_chip(part.field) : part.text);
			});
		});
	}

	add_line() {
		const $line = $(`<div class="image-view-settings-line">
			<span class="image-view-settings-handle" draggable="true"
				title="${__("Drag to reorder lines")}">${frappe.utils.icon("grip-vertical", "sm")}</span>
			<div class="image-view-settings-scroll">
				<div class="image-view-settings-editor" contenteditable="true" role="textbox"
					aria-label="${__("Card line")}"></div>
			</div>
			${this.field_select_html("add-field", __("+ Field"))}
			<button type="button" class="btn btn-xs btn-default" data-action="remove-line"
				title="${__("Remove line")}" aria-label="${__("Remove line")}">
				${frappe.utils.icon("delete", "sm")}
			</button>
		</div>`);
		this.$wrapper.find(".image-view-settings-lines").append($line);
		return $line.find(".image-view-settings-editor")[0];
	}

	make_chip(fieldname) {
		const label = frappe.utils.escape_html(this.field_labels[fieldname]);
		return $(`<span class="image-view-settings-chip" contenteditable="false" draggable="true"
			data-field="${frappe.utils.escape_html(fieldname)}">${label}<button type="button"
			class="image-view-settings-chip-remove" title="${__("Remove")}"
			aria-label="${__("Remove {0}", [label])}">${frappe.utils.icon("x", "xs")}</button></span>`)[0];
	}

	/** The parts of a line, in order: field chips and the literal text around them. */
	read_line(editor) {
		const parts = [];
		const read = (node) => {
			if (node.nodeType === Node.TEXT_NODE) {
				if (parts.at(-1)?.text !== undefined) parts.at(-1).text += node.data;
				else if (node.data) parts.push({ text: node.data });
			} else if (node.matches?.(".image-view-settings-chip")) {
				parts.push({ field: node.dataset.field });
			} else {
				node.childNodes.forEach(read);
			}
		};
		editor.childNodes.forEach(read);
		return parts.filter((part) => part.field || part.text);
	}

	update_field_options() {
		const used = new Set(
			this.$wrapper
				.find(".image-view-settings-chip")
				.get()
				.map((chip) => chip.dataset.field)
		);
		const options = this.sorted_fields
			.filter((fieldname) => !used.has(fieldname))
			.map(
				(fieldname) =>
					`<option value="${frappe.utils.escape_html(
						fieldname
					)}">${frappe.utils.escape_html(this.field_labels[fieldname])}</option>`
			)
			.join("");
		if (options === this.previous_options) return;
		this.previous_options = options;

		const $selects = this.$wrapper.find(".image-view-settings-select");
		$selects.find("option:not(:first-child)").remove();
		$selects.append(options);
	}

	/** A line left with only text after its last field is removed is dropped. */
	remove_line_without_fields(line) {
		if (!line || line.querySelector(".image-view-settings-chip")) return;
		const had_focus = line.contains(document.activeElement);
		const next =
			(line.nextElementSibling || line.previousElementSibling)?.querySelector(
				".image-view-settings-editor"
			) || this.$wrapper.find('[data-action="add-line"]')[0];
		line.remove();
		if (had_focus) next.focus();
	}

	insert_field(select) {
		const fieldname = select.value;
		select.value = "";
		if (!fieldname) return;

		const editor =
			select.dataset.action === "add-line"
				? this.add_line()
				: select
						.closest(".image-view-settings-line")
						.querySelector(".image-view-settings-editor");
		const chip = this.make_chip(fieldname);
		const range = this.carets.get(editor) || document.createRange();
		if (editor.contains(range.startContainer)) range.insertNode(chip);
		else editor.append(chip);

		// Keep fields apart: reuse the separator already used on the line, or ", ".
		const chips = [...editor.querySelectorAll(".image-view-settings-chip")];
		const index = chips.indexOf(chip);
		const separator = this.line_separator(editor) ?? ", ";
		const touches = (node) =>
			!node ||
			(node.nodeType === Node.TEXT_NODE && !node.data) ||
			node.matches?.(".image-view-settings-chip");
		if (index > 0 && touches(chip.previousSibling)) chip.before(separator);
		if (index < chips.length - 1 && touches(chip.nextSibling)) chip.after(separator);

		editor.focus();
		range.setStartAfter(chip);
		range.collapse(true);
		const selection = window.getSelection();
		selection.removeAllRanges();
		selection.addRange(range);
		this.update_field_options();
	}

	line_separator(editor) {
		const parts = this.read_line(editor);
		for (let i = 1; i < parts.length - 1; i++) {
			if (parts[i].text !== undefined && parts[i - 1].field && parts[i + 1].field) {
				return parts[i].text;
			}
		}
		return null;
	}

	bind_events() {
		const $wrapper = this.$wrapper;
		const me = this;

		$wrapper.on("change", ".image-view-settings-select", function () {
			me.insert_field(this);
		});

		$wrapper.on(
			"click",
			".image-view-settings-chip-remove, [data-action='remove-line']",
			function (e) {
				e.preventDefault();
				const line = this.closest(".image-view-settings-line");
				const chip = this.closest(".image-view-settings-chip");
				if (chip) {
					chip.remove();
					me.remove_line_without_fields(line);
				} else {
					line.remove();
				}
				me.update_field_options();
			}
		);

		// A click past a trailing chip can leave the caret at the start of the line.
		$wrapper.on("click", ".image-view-settings-editor", function (e) {
			const selection = window.getSelection();
			if (e.target !== this || !selection.isCollapsed || !this.lastChild) return;
			const range = document.createRange();
			range.selectNode(this.lastChild);
			const end = Array.from(range.getClientRects()).at(-1);
			if (
				end &&
				(e.clientY >= end.bottom || (e.clientY >= end.top && e.clientX >= end.right))
			) {
				selection.collapse(this, this.childNodes.length);
			}
		});

		// Remember the caret, so a field picked from the select goes where the user was typing.
		$wrapper.on("focusout", ".image-view-settings-editor", function () {
			const selection = window.getSelection();
			if (selection.rangeCount && this.contains(selection.focusNode)) {
				const range = document.createRange();
				range.setStart(selection.focusNode, selection.focusOffset);
				me.carets.set(this, range);
			}
		});

		$wrapper.on("beforeinput", ".image-view-settings-editor", function (e) {
			if (["insertParagraph", "insertLineBreak"].includes(e.originalEvent.inputType)) {
				e.preventDefault();
			} else if (this.querySelector(".image-view-settings-chip")) {
				me.edited_with_fields.add(this);
			}
		});

		$wrapper.on("input", ".image-view-settings-editor", function () {
			if (me.edited_with_fields.delete(this)) {
				me.remove_line_without_fields(this.closest(".image-view-settings-line"));
			}
			me.update_field_options();
		});

		$wrapper.on("paste", ".image-view-settings-editor", function (e) {
			e.preventDefault();
			const text = e.originalEvent.clipboardData
				.getData("text/plain")
				.replace(/\r\n?|\n/g, " ");
			if (this.querySelector(".image-view-settings-chip")) me.edited_with_fields.add(this);
			document.execCommand("insertText", false, text);
		});

		this.bind_drag_events();
	}

	bind_drag_events() {
		const $wrapper = this.$wrapper;
		let dragged = null;
		const clear_drop_target = () => $wrapper.find(".drop-target").removeClass("drop-target");

		$wrapper.on(
			"dragstart",
			".image-view-settings-chip, .image-view-settings-handle",
			function (e) {
				dragged = this;
				const transfer = e.originalEvent.dataTransfer;
				transfer.effectAllowed = "move";
				transfer.setData("text/plain", this.textContent);
				if (this.matches(".image-view-settings-handle")) {
					transfer.setDragImage(this.closest(".image-view-settings-line"), 10, 10);
				}
			}
		);

		$wrapper.on("dragend", ".image-view-settings-chip, .image-view-settings-handle", () => {
			dragged = null;
			clear_drop_target();
		});

		$wrapper.on("dragover", ".image-view-settings-line", function (e) {
			if (!dragged) return;
			e.preventDefault();
			if (this.classList.contains("drop-target")) return;
			clear_drop_target();
			this.classList.add("drop-target");
		});

		$wrapper.on("dragleave", ".image-view-settings-line", function (e) {
			if (!this.contains(e.relatedTarget)) this.classList.remove("drop-target");
		});

		$wrapper.on("drop", ".image-view-settings-line", (e) => {
			e.preventDefault();
			if (!dragged) return;
			const line = e.currentTarget;
			if (dragged.matches(".image-view-settings-handle")) {
				const dragged_line = dragged.closest(".image-view-settings-line");
				if (
					dragged_line.compareDocumentPosition(line) & Node.DOCUMENT_POSITION_FOLLOWING
				) {
					line.after(dragged_line);
				} else {
					line.before(dragged_line);
				}
			} else {
				const source = dragged.closest(".image-view-settings-line");
				const target_chip = e.target.closest(".image-view-settings-chip");
				if (target_chip) target_chip.before(dragged);
				else line.querySelector(".image-view-settings-editor").append(dragged);
				if (source !== line) this.remove_line_without_fields(source);
			}
			dragged = null;
			clear_drop_target();
		});
	}

	save(values) {
		const card_lines = this.$wrapper
			.find(".image-view-settings-editor")
			.get()
			.map((editor) => this.read_line(editor))
			.filter((parts) => parts.some((part) => part.field || part.text.trim()));

		this.save_settings({
			card_layout: values.card_layout || "Grid",
			cards_per_row: cint(values.cards_per_row) || 4,
			card_lines,
		});
	}

	reset() {
		this.save_settings({ card_layout: "Grid", cards_per_row: 4, card_lines: null });
	}

	save_settings(settings) {
		frappe.model.user_settings
			.save(this.doctype, this.image_view.view_name, settings)
			.then(() => {
				this.dialog.hide();
				this.on_save?.();
			});
	}
};
