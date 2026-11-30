/**
 * frappe.views.ImageView
 */
frappe.provide("frappe.views");

frappe.views.ImageView = class ImageView extends frappe.views.ListView {
	get view_name() {
		return "Image";
	}

	get show_saved_layout_menu() {
		return false;
	}

	setup_defaults() {
		return super.setup_defaults().then(() => {
			this.page_title = this.page_title + " " + __("Images");
		});
	}

	setup_view() {
		this.setup_columns();
		this.setup_check_events();
		this.setup_like();
	}

	get_view_settings() {
		return {
			label: __("Image View Settings", null, "Button in image view menu"),
			action: () => this.show_image_view_settings(),
			standard: true,
		};
	}

	show_image_view_settings() {
		new frappe.views.ImageViewSettings({
			image_view: this,
			on_save: async () => {
				this.user_settings = frappe.get_user_settings(this.doctype);
				await this.setup_fields();
				this.refresh();
			},
		});
	}

	/**
	 * Card settings saved per user for this doctype:
	 * - card_layout: "Grid" (large image above the title) or "Compact" (thumbnail beside the details)
	 * - cards_per_row: cards in a row for the compact layout
	 * - card_lines: lines shown under the title. Each line is a list of parts, either
	 *   `{ field: fieldname }` or `{ text: "literal text" }`.
	 */
	get card_settings() {
		const settings = this.view_user_settings;
		return {
			layout: settings.card_layout === "Compact" ? "Compact" : "Grid",
			cards_per_row: Math.min(Math.max(cint(settings.cards_per_row) || 4, 3), 5),
			lines: Array.isArray(settings.card_lines) ? settings.card_lines : null,
		};
	}

	get_detail_fields() {
		const title_field = this.meta.title_field || "name";
		return this.get_fields_in_list_view()
			.map((df) => df.fieldname)
			.filter((fieldname) => fieldname !== title_field);
	}

	get_card_lines() {
		const { lines } = this.card_settings;
		if (!lines) {
			return this.get_detail_fields()
				.slice(0, 3)
				.map((fieldname) => [{ field: fieldname }]);
		}
		return lines
			.filter(Array.isArray)
			.map((line) =>
				line.filter((part) =>
					part.field ? frappe.meta.has_field(this.doctype, part.field) : part.text
				)
			)
			.filter((line) => line.length);
	}

	get_card_line_fields() {
		return this.get_card_lines()
			.flat()
			.filter((part) => part.field)
			.map((part) => part.field);
	}

	async set_fields() {
		this.link_field_title_fields = {};
		this.fields = [
			"name",
			...this.get_fields_in_list_view().map((el) => el.fieldname),
			this.meta.title_field,
			this.meta.image_field,
			"_liked_by",
		];

		const line_fields = this.card_settings.lines ? this.get_card_line_fields() : [];
		this.fields.push(...line_fields);

		// Link fields of doctypes that show their title in links are fetched with that title.
		await Promise.all(
			line_fields.map((fieldname) => {
				const df = frappe.meta.get_docfield(this.doctype, fieldname);
				if (
					df?.fieldtype !== "Link" ||
					!frappe.boot.link_title_doctypes.includes(df.options)
				) {
					return null;
				}
				return new Promise((resolve) => {
					frappe.model.with_doctype(df.options, () => {
						const meta = frappe.get_meta(df.options);
						if (meta.show_title_field_in_link && meta.title_field) {
							this.link_field_title_fields[fieldname] = meta.title_field;
						}
						resolve();
					});
				});
			})
		);
	}

	prepare_data(data) {
		super.prepare_data(data);
		this.items = this.data.map((d) => {
			d._image_url = this.get_image_url(d);
			return d;
		});
	}

	render() {
		this.load_lib.then(() => {
			this.get_attached_images().then(() => {
				this.render_image_view();

				if (!this.gallery) {
					this.setup_gallery();
				} else {
					this.gallery.prepare_pswp_items(this.items, this.images_map);
				}
			});
		});
	}

	render_image_view() {
		const { layout, cards_per_row, lines } = this.card_settings;
		const compact = layout === "Compact";
		const html = this.items
			.map((item) => (compact ? this.compact_item_html(item) : this.item_html(item)))
			.join("");

		this.$page.find(".layout-main-section-wrapper").addClass("image-view");

		const container_class = [
			"image-view-container",
			compact ? "image-view-compact" : "",
			lines ? "has-card-lines" : "",
		].join(" ");

		this.$result.html(`
			<div class="${container_class}" style="--image-view-columns: ${cards_per_row}">
				${html}
			</div>
		`);

		this.render_count();
		this.prune_checked_docnames();
		this.set_rows_as_checked();
	}

	item_details_html(item) {
		// TODO: Image view field in DocType
		if (this.card_settings.lines) {
			const lines = this.get_card_lines_html(item)
				.map((line, index) => `<li class="${index ? "text-muted" : ""}">${line}</li>`)
				.join("");
			return `<div><ul class="list-unstyled image-view-info">${lines}</ul></div>`;
		}

		let info_fields = this.get_fields_in_list_view().map((el) => el.fieldname) || [];
		const title_field = this.meta.title_field || "name";
		info_fields = info_fields.filter((field) => field !== title_field);
		let info_html = `<div><ul class="list-unstyled image-view-info">`;
		let set = false;
		info_fields.forEach((field, index) => {
			if (item[field] && !set) {
				let value = frappe.utils.escape_html(__(item[field]));
				if (index == 0) info_html += `<li>${value}</li>`;
				else info_html += `<li class="text-muted">${value}</li>`;
				set = true;
			}
		});
		info_html += `</ul></div>`;
		return info_html;
	}

	item_html(item) {
		item._name = encodeURI(item.name);
		const encoded_name = item._name;
		const title = strip_html(item[this.meta.title_field || "name"]);
		const escaped_title = frappe.utils.escape_html(title);
		const escaped_name = frappe.utils.escape_html(item.name);
		const _class = !item._image_url ? "no-image" : "";
		const _html = item._image_url
			? `<img data-name="${encoded_name}" src="${frappe.utils.escape_html(
					item._image_url
			  )}" alt="${escaped_title}">`
			: `<span class="placeholder-text">
				${frappe.get_abbr(title)}
			</span>`;

		let details = this.item_details_html(item);

		const expand_button_html = item._image_url
			? `<div class="zoom-view" data-name="${encoded_name}">
				${frappe.utils.icon("expand", "xs")}
			</div>`
			: "";

		return `
			<div class="image-view-item ellipsis">
				<div class="image-view-header">
					<div>
						<input class="level-item list-row-checkbox hidden-xs"
							type="checkbox" data-name="${escape(item.name)}">
						${this.get_like_html(item)}
					</div>
				</span>
				</div>
				<div class="image-view-body ${_class}">
					<a data-name="${encoded_name}"
						title="${encoded_name}"
						href="${this.get_form_link(item)}"
					>
						<div class="image-field"
							data-name="${encoded_name}"
						>
							${_html}
						</div>
					</a>
					${expand_button_html}
				</div>
				<div class="image-view-footer">
					<div class="image-title">
						<span class="ellipsis" title="${escaped_title}">
							<a class="ellipsis" href="${this.get_form_link(item)}"
								title="${escaped_title}" data-doctype="${this.doctype}" data-name="${escaped_name}">
								${title}
							</a>
						</span>
					</div>
					${details}
				</div>
			</div>
		`;
	}

	/**
	 * Card lines for an item as HTML. A line reads: the text before its first field, the fields
	 * that have a value joined by the text written after each of them, and the text after its last
	 * field. A line whose fields are all empty is not shown.
	 */
	get_card_lines_html(item) {
		const escape = frappe.utils.escape_html;
		return this.get_card_lines()
			.map((line) => {
				let prefix = "";
				const fields = []; // { fieldname, after: text up to the next field }
				for (const part of line) {
					if (part.field) fields.push({ fieldname: part.field, after: "" });
					else if (fields.length) fields.at(-1).after += part.text;
					else prefix += part.text;
				}
				if (!fields.length) {
					return `<span class="image-view-line">${escape(prefix)}</span>`;
				}

				const present = fields
					.map((field) => ({
						...field,
						value: this.get_card_value(item, field.fieldname),
					}))
					.filter((field) => field.value);
				if (!present.length) return null;

				const suffix = fields.at(-1).after;
				let html = escape(prefix);
				let text = prefix;
				present.forEach((field, index) => {
					const separator = index < present.length - 1 ? field.after : suffix;
					html += `<span>${escape(field.value)}</span>${escape(separator)}`;
					text += field.value + separator;
				});
				return `<span class="image-view-line" title="${escape(text)}">${html}</span>`;
			})
			.filter(Boolean);
	}

	get_card_value(item, fieldname) {
		const value = item[fieldname];
		if (value === undefined || value === null || value === "") return "";

		const title_field = this.link_field_title_fields?.[fieldname];
		if (title_field && item[`${fieldname}_${title_field}`]) {
			return item[`${fieldname}_${title_field}`];
		}

		const df = frappe.meta.get_docfield(this.doctype, fieldname);
		const formatted = frappe.format(value, df, { only_value: true }, item);
		return strip_html(String(formatted ?? "")).trim();
	}

	compact_item_html(item) {
		item._name = encodeURI(item.name);
		const encoded_name = item._name;
		const title = strip_html(item[this.meta.title_field || "name"] || item.name);
		const escaped_title = frappe.utils.escape_html(title);
		const escaped_name = frappe.utils.escape_html(item.name);
		const form_link = this.get_form_link(item);

		const image_html = item._image_url
			? `<img data-name="${encoded_name}" src="${frappe.utils.escape_html(
					item._image_url
			  )}" alt="${escaped_title}">`
			: `<span class="placeholder-text">${frappe.get_abbr(title)}</span>`;
		const expand_button_html = item._image_url
			? `<div class="zoom-view" data-name="${encoded_name}"
				title="${__("View image")}">${frappe.utils.icon("expand", "xs")}</div>`
			: "";

		const lines = this.get_card_lines_html(item)
			.map((line) => `<div class="image-view-compact-line">${line}</div>`)
			.join("");

		return `
			<div class="image-view-item">
				<div class="image-view-thumb ${item._image_url ? "" : "no-image"}">
					<div class="image-field" data-name="${encoded_name}">${image_html}</div>
					${expand_button_html}
				</div>
				<div class="image-view-details">
					<div class="image-title">
						<a class="image-view-link" href="${form_link}" title="${escaped_title}"
							data-doctype="${this.doctype}" data-name="${escaped_name}">${title}</a>
					</div>
					${lines}
				</div>
				<div class="image-view-actions">
					<input class="list-row-checkbox hidden-xs" type="checkbox"
						data-name="${escape(item.name)}" aria-label="${__("Select")}">
					${this.get_like_html(item)}
				</div>
			</div>
		`;
	}

	get_attached_images() {
		return frappe
			.call({
				method: "frappe.core.api.file.get_attached_images",
				args: {
					doctype: this.doctype,
					names: this.items.map((i) => i.name),
				},
			})
			.then((r) => {
				this.images_map = Object.assign(this.images_map || {}, r.message);
			});
	}

	setup_gallery() {
		var me = this;
		this.gallery = new frappe.views.GalleryView({
			doctype: this.doctype,
			items: this.items,
			wrapper: this.$result,
			images_map: this.images_map,
		});
		this.$result.on("click", ".zoom-view", function (e) {
			e.preventDefault();
			e.stopPropagation();
			var name = $(this).data().name;
			name = decodeURIComponent(name);
			me.gallery.show(name);
			return false;
		});
	}

	get required_libs() {
		return [
			"assets/frappe/node_modules/photoswipe/src/photoswipe.css",
			"photoswipe.bundle.js",
		];
	}
};

frappe.views.GalleryView = class GalleryView {
	constructor(opts) {
		$.extend(this, opts);
		var me = this;
		me.prepare();
	}
	prepare() {
		// keep only one pswp dom element
		this.pswp_root = $("body > .pswp");
		if (this.pswp_root.length === 0) {
			var pswp = frappe.render_template("photoswipe_dom");
			this.pswp_root = $(pswp).appendTo("body");
		}
	}
	prepare_pswp_items(_items, _images_map) {
		var me = this;

		if (_items) {
			this.items = _items;
			this.images_map = _images_map;
		}

		return new Promise((resolve) => {
			const items = this.items
				.filter((i) => i.image !== null)
				.map(function (i) {
					const query = 'img[data-name="' + i._name + '"]';
					let el = me.wrapper.find(query).get(0);

					let width, height;
					if (el) {
						width = el.naturalWidth;
						height = el.naturalHeight;
					}

					if (!el) {
						el = me.wrapper.find('.image-field[data-name="' + i._name + '"]').get(0);
						width = el.getBoundingClientRect().width;
						height = el.getBoundingClientRect().height;
					}

					return {
						src: i._image_url,
						name: i.name,
						width: width,
						height: height,
					};
				});
			this.pswp_items = items;
			resolve();
		});
	}
	show(docname) {
		this.prepare_pswp_items().then(() => this._show(docname));
	}
	_show(docname) {
		const items = this.pswp_items;
		const item_index = items.findIndex((item) => item.name === docname);

		var options = {
			index: item_index,
			history: false,
			shareEl: false,
			dataSource: items,
		};

		// init
		this.pswp = new frappe.PhotoSwipe(options);
		this.pswp.init();
	}
};
