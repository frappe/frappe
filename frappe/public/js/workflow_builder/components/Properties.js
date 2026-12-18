import { h, resolveDynamicComponent, ref, computed, nextTick, watch } from "vue";
import { useStore } from "../store.js";

export default {
	setup() {
		let store = useStore();

		let title = ref("Workflow Details");

		watch(
			() => store.workflow_doc?.document_type,
			async (newDocType) => {
				if (!newDocType) return;
				await store.update_is_submittable();
				store.reset_non_submittable_states();
			}
		);

		let doc = computed(() => {
			return store.workflow.selected ? store.workflow.selected.data : store.workflow_doc;
		});

		let properties = computed(() => {
			nextTick(() => {
				let field = $(".field input[data-fieldname!='document_type']").first();
				if (field.val() === "") field.focus();
			});
			if (store.workflow.selected && "action" in store.workflow.selected.data) {
				title.value = __("Transition Properties");
				return store.transitionfields.filter((df) =>
					[
						"action",
						"allowed",
						"allow_self_approval",
						"condition",
						"transition_tasks",
					].includes(df.fieldname)
				);
			} else if (store.workflow.selected && "state" in store.workflow.selected.data) {
				title.value = __("State Properties");
				let allow_edit = store.statefields.find((df) => df.fieldname == "allow_edit");
				store.statefields = store.statefields.filter(
					(df) => !["allow_edit", "workflow_builder_id"].includes(df.fieldname)
				);
				store.statefields.splice(2, 0, allow_edit);

				return store.statefields.filter((df) => {
					if (df.fieldname == "doc_status") {
						df.options = ["Draft", "Submitted", "Cancelled"];
						df.description = "";
					}
					if (df.fieldname == "update_field") {
						df.options = store.workflow_doc_fields;
					}
					return true;
				});
			}
			title.value = __("Workflow Details");
			return store.workflowfields.filter(
				(df) =>
					!["states", "transitions", "workflow_data", "workflow_name"].includes(
						df.fieldname
					)
			);
		});
		function render_field(df) {
			const control = resolveDynamicComponent(df.fieldtype.replaceAll(" ", "") + "Control");
			return h("div", { class: "field", key: df.name }, [
				h(control, {
					df,
					value: doc.value[df.fieldname],
					modelValue: doc.value[df.fieldname],
					"onUpdate:modelValue": (value) => (doc.value[df.fieldname] = value),
					"data-fieldname": df.fieldname,
					"data-fieldtype": df.fieldtype,
					read_only: df.fieldname === "doc_status" && !store.is_submittable,
				}),
			]);
		}
		return () => [
			h("div", { class: "title" }, __(title.value)),
			h("div", { class: "properties" }, [
				h("div", { class: "control-data" }, [
					doc.value && h("div", properties.value.map(render_field)),
				]),
			]),
		];
	},
};
