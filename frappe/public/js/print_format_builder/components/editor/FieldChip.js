import { h, withDirectives, vModelText, computed, inject, nextTick, ref, watch } from "vue";
import { strip_unsafe_html } from "../../utils.js";
import { useFieldStyles } from "./useFieldRoot.js";
import { open_html_editor } from "../../composables/useHtmlEditorDialog.js";

export default {
	props: ["df", "field_orientation"],
	setup(props, { expose }) {
		const store = inject("$store");
		const { custom_style, text_style, static_text_style } = useFieldStyles(props);

		const editing = ref(false);
		const label_input = ref(null);
		watch(editing, (value) => {
			if (value) nextTick(() => label_input.value?.focus());
		});
		expose({ edit: () => (editing.value = true) });

		const SHORT_FIELDTYPE = {
			Data: "Data",
			Currency: "₹",
			Int: "Int",
			Float: "Float",
			Date: "Date",
			Datetime: "DateTime",
			Check: "Check",
			Select: "Select",
			Table: "Table",
			"Table MultiSelect": "Multi",
			"Long Text": "Text",
			Text: "Text",
			Link: "Link",
			Signature: "Sign",
			Attach: "File",
			"Attach Image": "Img",
			HTML: "HTML",
			Spacer: "Space",
			Divider: "Line",
			Image: "Img",
			Barcode: "Code",
			"Field Template": "Tmpl",
			Repeater: "Repeat",
		};
		const short_fieldtype = computed(
			() => SHORT_FIELDTYPE[props.df.fieldtype] || props.df.fieldtype?.substring(0, 5) || ""
		);

		const code_edit = computed(() => {
			if (props.df.fieldtype == "HTML") return { title: __("Edit HTML"), open: edit_html };
			if (props.df.fieldtype == "Typst")
				return { title: __("Edit Typst"), open: edit_typst };
			return null;
		});

		function edit_code({ title, key, field, clean }) {
			let d = new frappe.ui.Dialog({
				title,
				fields: [{ fieldname: key, fieldtype: "Code", ...field }],
				primary_action: (values) => {
					props.df[key] = clean(values[key]);
					d.hide();
				},
			});
			d.set_value(key, props.df[key]);
			d.show();
		}
		function edit_html() {
			open_html_editor({
				title: __("Edit HTML"),
				initial_html: props.df.html || "",
				doctype: store.meta.value?.name,
				docname: store.preview_doc_name.value,
				global_variables: store.layout.value?.global_variables,
				on_save: (html) => (props.df.html = html),
			});
		}
		function edit_typst() {
			edit_code({
				title: __("Edit Typst"),
				key: "typst",
				field: {
					label: __("Typst Markup"),
					description: __("Use {0} for values from the document.", [
						"{{ doc.field_name }}",
					]),
				},
				clean: (typst) => typst || "",
			});
		}
		function render_content(df) {
			if (df.fieldtype === "HTML" && df.html)
				return h("div", { class: "custom-html", innerHTML: strip_unsafe_html(df.html) });
			if (df.fieldtype === "Typst" && df.typst)
				return h("pre", { class: "typst-block-source" }, df.typst);
			if (df.fieldtype === "Field Template")
				return h("div", { class: "custom-html" }, df.label);
			if (df.fieldtype === "Static Text" && df.text)
				return h("div", { style: static_text_style.value }, df.text);
			if (df.fieldtype === "Image" && df.custom && df.image_url)
				return h("img", {
					src: df.image_url,
					class: "pf-builder-thumb",
					alt: df.label || "",
				});
			if (editing.value && !["HTML", "Typst"].includes(df.fieldtype)) {
				return withDirectives(
					h("input", {
						ref: label_input,
						class: "label-input",
						type: "text",
						placeholder: __("Label"),
						"onUpdate:modelValue": (value) => (df.label = value),
						onKeydown(e) {
							if (e.key === "Enter") editing.value = false;
						},
						onBlur: () => (editing.value = false),
					}),
					[[vModelText, df.label]]
				);
			}
			return df.label
				? h("span", df.label)
				: h(
						"i",
						{ class: "text-muted" },
						__("No Label") + " (" + (df.fieldname || "") + ")"
				  );
		}
		function action(title, icon, run, theme) {
			return h("button", {
				class: "es-button",
				"data-size": "xs",
				"data-variant": "ghost",
				"data-theme": theme,
				"data-icon-button": "true",
				title,
				onClick(e) {
					e.stopPropagation();
					run(e);
				},
				innerHTML: frappe.utils.icon(icon, "sm"),
			});
		}
		function table_preview(df) {
			if (!["Table", "Repeater"].includes(df.fieldtype)) return;
			const hint = (label) => h("span", { class: "text-muted no-columns-hint" }, label);
			let columns;
			if (df.fieldtype === "Table") {
				columns = df.table_columns?.length
					? df.table_columns.map((tf) =>
							h(
								"span",
								{
									class: "table-col-chip",
									key: tf.fieldname,
									title: tf.label || tf.fieldname,
								},
								tf.label ||
									(tf.fieldtype === "Blank" ? __("Blank column") : tf.fieldname)
							)
					  )
					: [hint(__("No columns configured"))];
			} else {
				columns = [
					df.source
						? h("span", { class: "table-col-chip" }, df.source)
						: hint(__("No source table selected")),
				];
			}
			return h("div", { class: "table-preview" }, [
				h("div", { class: "table-columns-list" }, columns),
			]);
		}
		return () => {
			const { df, field_orientation } = props;
			return [
				h(
					"div",
					{
						class: [
							"field-row",
							{ "field-row--lr": field_orientation === "left-right" },
						],
						style: {
							textAlign: df.align || "left",
							...text_style.value,
							...custom_style.value,
						},
					},
					[
						h("div", {
							class: "drag-handle field-drag-handle",
							innerHTML: frappe.utils.icon("grip", "xs"),
						}),
						h("div", { class: "field-body" }, [
							h("div", { class: "field-content" }, [render_content(df)]),
							h("div", { class: "field-meta" }, [
								h("span", { class: "es-badge" }, short_fieldtype.value),
								h("div", { class: "field-actions" }, [
									code_edit.value &&
										action(
											code_edit.value.title,
											"pencil",
											code_edit.value.open
										),
									action(
										__("Remove field"),
										"x",
										() => store.remove_field(df),
										"red"
									),
								]),
							]),
						]),
					]
				),
				table_preview(df),
			];
		};
	},
};
