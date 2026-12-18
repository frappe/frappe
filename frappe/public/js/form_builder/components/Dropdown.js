import { createPopper } from "@popperjs/core";
import { h, Teleport, withModifiers, inject, nextTick, ref, computed } from "vue";
import { onClickOutside } from "@vueuse/core";

export default {
	props: {
		options: {
			type: Array,
			required: true,
		},
		placement: {
			type: String,
			default: "bottom-end",
		},
	},
	setup(props, { slots }) {
		const autocomplete_area = inject("autocomplete_area");

		const show = ref(false);

		const dropdown_btn_ref = ref(null);
		const dropdown_ref = ref(null);
		const popper = ref(null);

		onClickOutside(dropdown_btn_ref, () => (show.value = false), { ignore: [dropdown_ref] });

		const groups = computed(() => {
			let _groups = props.options[0]?.group
				? props.options
				: [{ group: "", items: props.options }];

			return _groups.map((group, i) => {
				return {
					key: i,
					group: group.group,
					items: group.items,
				};
			});
		});

		function setupPopper() {
			if (!popper.value) {
				popper.value = createPopper(dropdown_btn_ref.value, dropdown_ref.value, {
					placement: props.placement,
					modifiers: [
						{
							name: "offset",
							options: {
								offset: [0, 4],
							},
						},
					],
				});
			} else {
				popper.value.update();
			}
		}

		function toggle_fieldtype_options() {
			show.value = !show.value;
			nextTick(() => setupPopper());
		}

		function action(clickEvent) {
			clickEvent && clickEvent();
			show.value = false;
		}

		return () =>
			h(
				"button",
				{
					ref: dropdown_btn_ref,
					class: "dropdown-btn btn btn-xs btn-icon",
					onClick: withModifiers(toggle_fieldtype_options, ["stop"]),
				},
				[
					slots.default?.() ??
						h("div", { innerHTML: frappe.utils.icon("ellipsis", "sm") }),
					h(Teleport, { to: autocomplete_area.value }, [
						h("div", { class: "dropdown", ref: dropdown_ref }, [
							h(
								"div",
								{
									class: "dropdown-options",
									style: { display: show.value ? "" : "none" },
								},
								groups.value.map((group) =>
									h("div", { class: "groups", key: group.key }, [
										group.group &&
											h("div", { class: "group-title" }, __(group.group)),
										...group.items.map((item) =>
											h(
												"div",
												{
													class: "dropdown-option",
													key: item.label,
													title: item.tooltip,
												},
												[
													h(
														"button",
														{
															class: "dropdown-item",
															onClick: withModifiers(
																() => action(item.onClick),
																["stop"]
															),
														},
														__(item.label)
													),
												]
											)
										),
									])
								)
							),
						]),
					]),
				]
			);
	},
};
