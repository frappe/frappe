import { h, computed, inject, onMounted, onUnmounted, ref, watch } from "vue";
import Autocomplete from "../../vue-components/Autocomplete.js";
import ToggleRow from "./inspector/ToggleRow.js";
import InspectorRow from "./inspector/InspectorRow.js";
import SpacingRow from "./inspector/SpacingRow.js";
import InspectorSection from "./inspector/InspectorSection.js";
import ColorInput from "./inspector/ColorInput.js";
import DeskControl from "./DeskControl.js";
import ImageUploadControl from "./inspector/ImageUploadControl.js";
import SliderRow from "./inspector/SliderRow.js";
import StepperRow from "./inspector/StepperRow.js";

export default {
	setup() {
		let store = inject("$store");
		let { print_format, letterhead, layout } = store;
		let { typst_blockers, has_typst_block } = store;

		let google_fonts = ref([]);

		let renderer = computed(() => print_format.value?.pdf_generator || "PlutoPrint");
		let hint_icon = ref(null);
		let renderer_hint = computed(() => {
			if (typst_blockers.value.length) {
				const items = typst_blockers.value.map((b) => "• " + b);
				return [__("Typst cannot render:"), ...items].join("\n");
			}
			if (has_typst_block.value) {
				return __("Chromium unavailable: this format uses a Typst block.");
			}
			return ["Typst", "PlutoPrint"].includes(renderer.value) ? __("Experimental") : "";
		});
		let hint_tooltip = null;
		watch(
			[hint_icon, renderer_hint],
			([el, text]) => {
				hint_tooltip?.destroy();
				hint_tooltip = null;
				if (!el || !text) return;
				frappe.ui.tooltip(el, { text, text_align: "start" });
				hint_tooltip = $(el).data("es-tooltip");
			},
			{ flush: "post" }
		);
		onUnmounted(() => hint_tooltip?.destroy());

		const paper_sizes = [
			{ label: __("Default"), value: "" },
			...frappe.meta.get_print_sizes().map((s) => ({ label: __(s), value: s })),
		];

		function clamp_page_mm(value) {
			return Math.min(5000, Math.max(10, value || 10));
		}

		function set_page(key, value) {
			const page = { ...layout.value.page, [key]: value };
			if (page.size === "Custom") {
				page.width ??= 210;
				page.height ??= 297;
			} else {
				delete page.width;
				delete page.height;
			}
			if (!page.size) delete page.size;
			if (page.orientation !== "Landscape") delete page.orientation;
			if (Object.keys(page).length) layout.value.page = page;
			else delete layout.value.page;
		}

		function set_background_image(image) {
			if (!image) {
				delete layout.value.background;
				return;
			}
			layout.value.background = { opacity: 100, ...layout.value.background, image };
		}

		function set_renderer(value) {
			if (value !== "Typst" && has_typst_block.value) return;
			print_format.value.pdf_generator = value;
		}
		let font_options = computed(() => [
			{ label: __("Default"), value: "" },
			...google_fonts.value.map((f) => ({ label: f, value: f })),
		]);

		const MARGIN_FIELDS = {
			top: "margin_top",
			right: "margin_right",
			bottom: "margin_bottom",
			left: "margin_left",
		};
		let page_margins = computed(() =>
			Object.fromEntries(
				Object.entries(MARGIN_FIELDS).map(([side, f]) => [
					side,
					print_format.value[f] ?? 0,
				])
			)
		);
		function set_margins(sides) {
			for (const [side, f] of Object.entries(MARGIN_FIELDS)) {
				print_format.value[f] = Math.max(0, parseFloat(sides[side]) || 0);
			}
		}

		let page_number_positions = computed(() => [
			{ label: __("Hide"), value: "Hide" },
			{ label: __("Top Left"), value: "Top Left" },
			{ label: __("Top Center"), value: "Top Center" },
			{ label: __("Top Right"), value: "Top Right" },
			{ label: __("Bottom Left"), value: "Bottom Left" },
			{ label: __("Bottom Center"), value: "Bottom Center" },
			{ label: __("Bottom Right"), value: "Bottom Right" },
		]);

		// ── colors ─────────────────────────────────────────────────
		const color_settings = [
			{ fieldname: "label_color", label: __("Label color") },
			{ fieldname: "value_color", label: __("Value color") },
		];
		const letterhead_df = {
			fieldname: "letter_head",
			fieldtype: "Link",
			options: "Letter Head",
			placeholder: __("No letter head"),
		};
		const roles_df = {
			fieldname: "roles",
			fieldtype: "Table MultiSelect",
			options: "Has Role",
		};
		function set_roles(rows) {
			const roles = (rows || []).map((row) => row.role).filter(Boolean);
			const current = (print_format.value.roles || []).map((row) => row.role);
			if (roles.join("\n") === current.join("\n")) return;
			print_format.value.roles = roles.map((role) => ({ role }));
		}
		function set_letterhead(name) {
			if (name === (letterhead.value?.name || "")) return;
			name ? store.change_letterhead(name) : store.remove_letterhead();
		}

		onMounted(() => {
			let method =
				"frappe.printing.page.print_format_builder.print_format_builder.get_google_fonts";
			frappe.call(method).then((r) => {
				google_fonts.value = r.message || [];
				if (
					print_format.value.font &&
					!google_fonts.value.includes(print_format.value.font)
				) {
					google_fonts.value.push(print_format.value.font);
				}
			});
		});
		function row(label, content) {
			return h(InspectorRow, { label }, content);
		}
		function select(value, options, change) {
			return h(
				"select",
				{
					class: "form-control form-control-sm pfb-insp-select",
					value,
					onChange: (e) => change(e.target.value),
				},
				options.map((o) =>
					h("option", { key: o.value, value: o.value, disabled: o.disabled }, o.label)
				)
			);
		}
		function text_controls() {
			const doc = print_format.value;
			return [
				row(__("Font"), () =>
					h(Autocomplete, {
						options: font_options.value,
						modelValue: doc.font || "",
						placeholder: __("Default"),
						onSelect: (o) => (doc.font = o.value),
					})
				),
				row(__("Font size"), () =>
					h("input", {
						type: "number",
						class: "form-control form-control-sm pfb-insp-input",
						placeholder: "14",
						value: doc.font_size,
						onChange: (e) => (doc.font_size = parseFloat(e.target.value) || 14),
					})
				),
				...color_settings.map(({ label, fieldname }) =>
					h(InspectorRow, { key: fieldname, label }, () =>
						h(ColorInput, {
							fieldname,
							modelValue: doc[fieldname] || "",
							placeholder: __("Default"),
							"onUpdate:modelValue": (v) => (doc[fieldname] = v || null),
						})
					)
				),
				h(ToggleRow, {
					label: __("Colon after labels"),
					modelValue: !!doc.show_label_colon,
					"onUpdate:modelValue": (v) => (doc.show_label_colon = v ? 1 : 0),
				}),
			];
		}
		function page_controls() {
			const { page, background } = layout.value;
			const dimension = (label, key) =>
				h(StepperRow, {
					label,
					modelValue: page[key],
					min: 10,
					step: 5,
					unit: "mm",
					decimals: true,
					"onUpdate:modelValue": (v) => set_page(key, clamp_page_mm(v)),
				});
			return [
				row(__("Paper size"), () =>
					select(page?.size || "", paper_sizes, (v) => set_page("size", v))
				),
				page?.size === "Custom" && dimension(__("Width"), "width"),
				page?.size === "Custom" && dimension(__("Height"), "height"),
				row(__("Orientation"), () =>
					select(
						page?.orientation || "Portrait",
						[
							{ value: "Portrait", label: __("Portrait") },
							{ value: "Landscape", label: __("Landscape") },
						],
						(v) => set_page("orientation", v)
					)
				),
				h(SpacingRow, {
					label: __("Margins (mm)"),
					modelValue: page_margins.value,
					"onUpdate:modelValue": set_margins,
				}),
				row(__("Background"), () =>
					h(ImageUploadControl, {
						modelValue: background?.image || "",
						"onUpdate:modelValue": set_background_image,
					})
				),
				background?.image &&
					h(
						SliderRow,
						{
							label: __("Opacity"),
							min: 0,
							max: 100,
							modelValue: background.opacity ?? 100,
							"onUpdate:modelValue": (v) => (background.opacity = v),
						},
						() =>
							h(
								"span",
								{ class: "pfb-insp-hint text-muted" },
								(background.opacity ?? 100) + "%"
							)
					),
			];
		}
		function output_controls() {
			const doc = print_format.value;
			return [
				h(
					InspectorRow,
					{ label: __("PDF renderer") },
					{
						label: () =>
							h("span", { class: "pfb-label-with-hint" }, [
								__("PDF renderer"),
								renderer_hint.value &&
									h("span", {
										ref: hint_icon,
										class: "pfb-hint-icon",
										innerHTML: frappe.utils.icon("info", "xs"),
									}),
							]),
						default: () =>
							select(
								renderer.value,
								[
									{
										value: "chrome",
										label: __("Chromium"),
										disabled: has_typst_block.value,
									},
									{
										value: "PlutoPrint",
										label: __("PlutoPrint (light)"),
										disabled: has_typst_block.value,
									},
									{
										value: "Typst",
										label: __("Typst (fast)"),
										disabled: typst_blockers.value.length > 0,
									},
								],
								set_renderer
							),
					}
				),
				renderer.value === "Typst" &&
					row(__("PDF standard"), () =>
						select(
							doc.pdf_standard || "",
							[
								{ value: "", label: __("None") },
								{ value: "PDF/A-2b", label: "PDF/A-2b" },
								{ value: "PDF/A-3b", label: "PDF/A-3b" },
							],
							(v) => (doc.pdf_standard = v)
						)
					),
				row(__("Letter head"), () =>
					h(DeskControl, {
						df: letterhead_df,
						modelValue: letterhead.value?.name || "",
						"onUpdate:modelValue": set_letterhead,
					})
				),
				row(__("Page numbers"), () =>
					select(
						doc.page_number,
						page_number_positions.value,
						(v) => (doc.page_number = v)
					)
				),
			];
		}
		function editor(target, key, placeholder) {
			return h("textarea", {
				class: "form-control form-control-sm pfb-css-input",
				placeholder,
				spellcheck: "false",
				rows: "8",
				value: target[key] || "",
				onInput: (e) => (target[key] = e.target.value),
			});
		}
		return () =>
			h("div", { class: "pfb-settings" }, [
				h(InspectorSection, { label: __("Text") }, text_controls),
				h(InspectorSection, { label: __("Page") }, page_controls),
				h(InspectorSection, { label: __("Output") }, output_controls),
				h(InspectorSection, { label: __("Access") }, () => [
					h(DeskControl, {
						df: roles_df,
						modelValue: print_format.value.roles || [],
						"onUpdate:modelValue": set_roles,
					}),
					h(
						"span",
						{ class: "pfb-insp-hint text-muted" },
						__(
							"If set, only users with one of these roles can print with this format."
						)
					),
				]),
				h(
					InspectorSection,
					{ label: __("Global variables"), initOpen: !!layout.value.global_variables },
					() => [
						editor(
							layout.value,
							"global_variables",
							__("{% set total_qty = doc.items | sum(attribute='qty') %}")
						),
						h(
							"div",
							{ class: "pfb-insp-hint text-muted" },
							__(
								"Set them with {0}. Every HTML block in this format can use them.",
								["{% set %}"]
							)
						),
					]
				),
				h(InspectorSection, { label: __("Custom CSS"), initOpen: false }, () =>
					editor(print_format.value, "css", __(".print-format p { margin: 0; }"))
				),
			]);
	},
};
