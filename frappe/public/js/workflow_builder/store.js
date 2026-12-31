import { defineStore } from "pinia";
import { ref } from "vue";
import { get_workflow_elements, validate_transitions } from "./utils";
import { useManualRefHistory, onKeyDown } from "@vueuse/core";

export const useStore = defineStore("workflow-builder-store", () => {
	let workflow_name = ref(null);
	let workflow_doc = ref(null);
	let workflow_doc_fields = ref([]);
	let workflow = ref({ elements: [], selected: null });
	let workflowfields = ref([]);
	let statefields = ref([]);
	let transitionfields = ref([]);
	let ref_history = ref(null);
	let is_submittable = ref(true);
	let saved_states = [];

	async function fetch() {
		await frappe.model.clear_doc("Workflow", workflow_name.value);
		await frappe.model.with_doc("Workflow", workflow_name.value);

		workflow_doc.value = frappe.get_doc("Workflow", workflow_name.value);
		saved_states = workflow_doc.value.states.map((state) => state.state);
		await frappe.model.with_doctype(workflow_doc.value.document_type);

		if (!workflowfields.value.length) {
			await frappe.model.with_doctype("Workflow");
			workflowfields.value = frappe.get_meta("Workflow").fields.map((df) => ({ ...df }));
		}

		if (!statefields.value.length) {
			await frappe.model.with_doctype("Workflow Document State");
			statefields.value = frappe
				.get_meta("Workflow Document State")
				.fields.map((df) => ({ ...df }));
		}

		if (!transitionfields.value.length) {
			await frappe.model.with_doctype("Workflow Transition");
			transitionfields.value = frappe
				.get_meta("Workflow Transition")
				.fields.map((df) => ({ ...df }));
		}

		if (!workflow_doc_fields.value.length) {
			let doc_type = workflow_doc.value.document_type;
			await frappe.model.with_doctype(doc_type);
			workflow_doc_fields.value = frappe.meta
				.get_docfields(doc_type, null, {
					fieldtype: ["not in", frappe.model.no_value_type],
				})
				.sort((a, b) => {
					if (a.label && b.label) {
						return a.label.localeCompare(b.label);
					}
				})
				.map((df) => ({
					label: `${df.label || __("No Label")} (${df.fieldtype})`,
					value: df.fieldname,
				}));
		}

		const workflow_data =
			(workflow_doc.value.workflow_data &&
				typeof workflow_doc.value.workflow_data == "string" &&
				JSON.parse(workflow_doc.value.workflow_data)) ||
			[];

		workflow.value.elements = get_workflow_elements(workflow_doc.value, workflow_data);

		await update_is_submittable();
		reset_non_submittable_states();

		setup_undo_redo();
		setup_breadcrumbs();
	}

	function reset_changes() {
		fetch();
	}

	async function save_changes(ignore_warning) {
		frappe.dom.freeze(__("Saving..."));

		try {
			let doc = workflow_doc.value;
			doc.states = get_updated_states();
			doc.transitions = get_updated_transitions();
			validate_workflow(doc);
			const workflow_data = clean_workflow_data();
			doc.workflow_data = JSON.stringify(workflow_data);
			if (!ignore_warning) {
				const state_count = await frappe.xcall(
					"frappe.workflow.doctype.workflow.workflow.get_workflow_state_count",
					{
						doctype: doc.document_type,
						workflow_state_field: doc.workflow_state_field,
						states: doc.states.map((state) => state.state),
					}
				);
				const orphaned = state_count?.filter((row) =>
					saved_states.includes(row[doc.workflow_state_field])
				);
				if (orphaned?.length) {
					warn_orphaned_states(doc.workflow_state_field, orphaned);
					return;
				}
			}
			await frappe.db.set_value("Workflow", doc.name, doc);
			frappe.toast(__("Workflow updated successfully"));
			fetch();
		} catch (e) {
			console.error(e);
		} finally {
			frappe.dom.unfreeze();
		}
	}

	function warn_orphaned_states(state_field, orphaned) {
		const rows = orphaned
			.map(
				(row) =>
					`<tr><td>${frappe.utils.escape_html(row[state_field])}</td><td>${
						row.count
					}</td></tr>`
			)
			.join("");
		frappe.warn(
			__("Workflow States Don't Exist"),
			`<p class="bold">${__("Are you sure you want to save this document?")}</p>
			<p>${__(
				"There are documents which have workflow states that do not exist in this Workflow. It is recommended that you add these states to the Workflow and change their states before removing these states."
			)}</p>
			<table class="table table-bordered">
				<thead><tr><th>${__("State")}</th><th>${__("Count")}</th></tr></thead>
				<tbody>${rows}</tbody>
			</table>`,
			() => save_changes(true),
			__("Save Anyway")
		);
	}

	function validate_workflow(doc) {
		if (doc.is_active && (!doc.states.length || !doc.transitions.length)) {
			let message = "Workflow must have atleast one state and transition";
			frappe.throw({
				message: __(message),
				title: __("Missing Values Required"),
				indicator: "orange",
			});
		}
	}

	function clean_workflow_data() {
		return workflow.value.elements.map((el) => {
			const {
				selected,
				dragging,
				resizing,
				data,
				events,
				initialized,
				sourceNode,
				targetNode,
				...obj
			} = el;

			if (el.type == "action") {
				obj.data = {
					from_id: data.from_id,
					to_id: data.to_id,
				};
			}

			return obj;
		});
	}

	function setup_breadcrumbs() {
		frappe.pages["workflow-builder"]?.page?.set_breadcrumbs([
			{ label: __("Workflow"), href: "/desk/workflow" },
			{
				label: __(workflow_name.value),
				href: `/desk/workflow/${encodeURIComponent(workflow_name.value)}`,
			},
			{ label: __("Workflow Builder") },
		]);
	}

	async function update_is_submittable() {
		if (!workflow_doc.value?.document_type) {
			is_submittable.value = true;
			return;
		}
		await frappe.model.with_doctype(workflow_doc.value.document_type);
		is_submittable.value =
			frappe.get_meta(workflow_doc.value.document_type)?.is_submittable || false;
	}

	function reset_non_submittable_states() {
		if (is_submittable.value) return;

		let has_affected_states = false;
		workflow.value.elements.forEach((el) => {
			if (el.type === "state" && el.data.doc_status && el.data.doc_status !== "Draft") {
				has_affected_states = true;
				el.data.doc_status = "Draft";
			}
		});

		if (has_affected_states) {
			frappe.msgprint({
				title: __("Doc Status Reset"),
				message: __(
					"The <strong>Doc Status</strong> for all states has been reset to <strong>Draft</strong> because <strong>{0}</strong> is not submittable",
					[workflow_doc.value.document_type]
				),
				indicator: "orange",
			});
		}
	}

	function get_state_df(data) {
		let doc_status_map = {
			Draft: 0,
			Submitted: 1,
			Cancelled: 2,
		};
		return { ...data, doc_status: is_submittable.value ? doc_status_map[data.doc_status] : 0 };
	}

	function get_updated_states() {
		let states = [];
		workflow.value.elements.forEach((element) => {
			if (element.type == "state") {
				element.data.workflow_builder_id = element.id;
				states.push(get_state_df(element.data));
			}
		});
		return states;
	}

	function get_transition_df(data) {
		return data;
	}

	function get_updated_transitions() {
		let transitions = [];
		let actions = [];

		workflow.value.elements.forEach((element) => {
			if (element.type == "action") {
				element.data.workflow_builder_id = element.id;
				actions.push(element);
			}
		});

		actions.forEach((action) => {
			let states = workflow.value.elements.filter((e) => e.type == "state");

			let state = states.find(
				(state) => state.data.workflow_builder_id == action.data.from_id
			);
			let next_state = states.find(
				(state) => state.data.workflow_builder_id == action.data.to_id
			);

			let error = validate_transitions(state.data, next_state.data);
			if (error) {
				frappe.throw({
					message: error,
					title: __("Invalid Transition"),
				});
			}
			transitions.push(
				get_transition_df({
					...action.data,
					state: state.data.state,
					next_state: next_state.data.state,
				})
			);
		});

		return transitions;
	}

	let undo_redo_keyboard_event = () =>
		onKeyDown(true, (e) => {
			if (!ref_history.value) return;
			if (e.ctrlKey || e.metaKey) {
				if (e.key === "z" && !e.shiftKey && ref_history.value.canUndo) {
					ref_history.value.undo();
				} else if (e.key === "z" && e.shiftKey && ref_history.value.canRedo) {
					ref_history.value.redo();
				}
			}
		});

	function setup_undo_redo() {
		ref_history.value = useManualRefHistory(workflow, { clone: true });
		undo_redo_keyboard_event();
	}

	return {
		workflow_name,
		workflow_doc,
		workflow_doc_fields,
		workflow,
		workflowfields,
		statefields,
		transitionfields,
		ref_history,
		fetch,
		reset_changes,
		save_changes,
		setup_undo_redo,
		is_submittable,
		update_is_submittable,
		reset_non_submittable_states,
	};
});
