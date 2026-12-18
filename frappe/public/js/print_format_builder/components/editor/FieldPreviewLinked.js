import { h, computed, inject, ref, watch, watchEffect } from "vue";
import { useDoctypeFields } from "../../composables/useDoctypeFields.js";
import { linked_target } from "../../composables/linkedValues.js";

export default {
	props: ["df"],
	setup(props) {
		const store = inject("$store");

		let value = ref("");
		let placeholder = computed(() =>
			store.preview_doc.value ? "" : props.df.link_path || __("No linked field set")
		);

		let link_options = computed(() => {
			const link_fieldname = (props.df.link_path || "").split(".")[0];
			return (store.meta.value?.fields || []).find(
				(f) => f.fieldname === link_fieldname && f.fieldtype === "Link"
			)?.options;
		});
		let target_fields = useDoctypeFields(link_options);
		let is_image = computed(() => {
			const target = (props.df.link_path || "").split(".")[1];
			return (
				target_fields.value.find((f) => f.fieldname === target)?.fieldtype ===
				"Attach Image"
			);
		});

		const cache = {};
		let pending_key = null;
		watch(
			() => store.preview_doc.value?.name,
			() => Object.keys(cache).forEach((k) => delete cache[k])
		);

		watchEffect(() => {
			value.value = "";
			pending_key = null;
			const target = linked_target(props.df, store.meta.value, store.preview_doc.value);
			if (!target || !target_fields.value.some((f) => f.fieldname === target.fieldname))
				return;
			const { key, fieldname: target_fieldname } = target;
			pending_key = key;
			cache[key] ??= frappe.db
				.get_value(target.doctype, target.name, target_fieldname)
				.then((r) => r?.message?.[target_fieldname] ?? "")
				.catch(() => {
					delete cache[key];
					return "";
				});
			cache[key].then((v) => {
				store.linked_values.value[key] = v;
				if (pending_key === key) value.value = v;
			});
		});
		return () => {
			const { df } = props;
			return [
				df.label &&
					df.show_label !== "hide" &&
					h(
						"div",
						{
							class: ["label", { "label--no-colon": df.hide_colon }],
							style: { color: df.label_color },
						},
						df.label
					),
				is_image.value && value.value
					? h("div", { class: "value" }, [
							h("img", {
								style: { maxWidth: "100%", width: df.width || "100%" },
								src: value.value,
							}),
					  ])
					: h(
							"div",
							{
								class: ["value", { "text-muted": !value.value }],
								style: { color: df.value_color },
							},
							value.value || placeholder.value
					  ),
			];
		};
	},
};
