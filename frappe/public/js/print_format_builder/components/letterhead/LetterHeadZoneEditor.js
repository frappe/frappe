import { render_jinja_html } from "../../utils.js";
import { zone_fields } from "./zone_fields.js";
import { h, ref, watch, onMounted, inject, computed } from "vue";

export default {
	props: {
		zone: { type: String, required: true }, // 'header' | 'footer'
	},
	setup(props) {
		let store = inject("$store");
		let { letterhead, layout } = store;

		const F = computed(() => zone_fields(props.zone));

		let preview_doc = computed(() => store.preview_doc.value);
		let rendered_content = ref(null);
		let render_failed = ref(false);
		let render_pending = ref(false);

		let zone_content = computed(() => letterhead.value?.[F.value.content] ?? "");
		let is_selected = computed(() =>
			props.zone === "header"
				? store.selected_letterhead.value
				: store.selected_lh_footer.value
		);
		let empty_label = computed(() => {
			if (!letterhead.value) return "";
			return props.zone === "header"
				? __("No header in {0}, click to add one", [letterhead.value.name])
				: __("No footer in {0}, click to add one", [letterhead.value.name]);
		});

		function select_zone() {
			store.select_letterhead({ footer: props.zone !== "header" });
		}

		let render_again = false;
		async function refresh_rendered_content() {
			const doc = preview_doc.value;
			const content = zone_content.value;
			if (!doc || !content) {
				rendered_content.value = null;
				render_failed.value = false;
				return;
			}
			if (render_pending.value) {
				render_again = true;
				return;
			}
			render_pending.value = true;
			try {
				rendered_content.value = await render_jinja_html(
					content,
					store.meta.value?.name,
					store.preview_doc_name.value
				);
				render_failed.value = rendered_content.value === null;
			} finally {
				render_pending.value = false;
				if (render_again) {
					render_again = false;
					refresh_rendered_content();
				}
			}
		}

		watch([preview_doc, zone_content], refresh_rendered_content, { immediate: true });

		// ── Image-based content builder ───────────────────────────
		function build_image_content() {
			if (!letterhead.value) return;
			const lh = letterhead.value;
			const f = F.value;
			if ((lh[f.source] || "Image") !== "Image") return;
			if (!lh[f.image] || !lh[f.width] || !lh[f.height]) return;
			const dim = lh[f.width] > lh[f.height] ? "width" : "height";
			const dim_val = lh[f[dim]];
			lh[f.content] = `<div style="text-align:${(lh[f.align] || "Left").toLowerCase()}">
<img src="${lh[f.image]}" alt="${frappe.utils.escape_html(
				lh.name
			)}" ${dim}="${dim_val}" style="${dim}:${dim_val}px">
</div>`;
		}

		watch(
			() => {
				if (!letterhead.value) return null;
				const f = F.value;
				return [
					letterhead.value[f.source],
					letterhead.value[f.image],
					letterhead.value[f.align],
					letterhead.value[f.width],
					letterhead.value[f.height],
				];
			},
			build_image_content,
			{ deep: true }
		);

		onMounted(() => {
			if (
				props.zone === "header" &&
				!letterhead.value &&
				layout.value?.letter_head == null
			) {
				const lh_name = frappe.boot.sysdefaults.letter_head;
				if (lh_name) store.change_letterhead(lh_name, { keep_clean: true });
			}
		});
		function content() {
			if (!letterhead.value) return h("div", { class: "lh-zone-blank" });
			if (!zone_content.value)
				return h("div", { class: "lh-zone-empty" }, [
					h("span", { innerHTML: frappe.utils.icon("image", "sm") }),
					h("span", empty_label.value),
				]);
			return h("div", { class: "letter-head" }, [
				preview_doc.value && render_failed.value
					? h(
							"span",
							{ class: "text-muted" },
							__("Couldn't render this letter head for the previewed document")
					  )
					: h("div", {
							innerHTML: preview_doc.value
								? rendered_content.value ?? zone_content.value
								: zone_content.value,
					  }),
			]);
		}
		return () =>
			h(
				"div",
				{
					class: ["lh-zone", { "lh-zone--selected": is_selected.value }],
					onClick(e) {
						e.stopPropagation();
						select_zone();
					},
				},
				[content()]
			);
	},
};
