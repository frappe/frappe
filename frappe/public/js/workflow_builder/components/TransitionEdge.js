import { h, computed, nextTick, watch } from "vue";
import { getSmoothStepPath, SmoothStepEdge, useVueFlow, EdgeLabelRenderer } from "@vue-flow/core";

export default {
	props: {
		id: { type: String, required: true },
		sourceX: { type: Number, required: true },
		sourceY: { type: Number, required: true },
		targetX: { type: Number, required: true },
		targetY: { type: Number, required: true },
		sourcePosition: { type: String, required: false },
		targetPosition: { type: String, required: false },
		sourceHandle: { type: String, required: false },
		targetHandle: { type: String, required: false },
		source: { type: String, required: false },
		target: { type: String, required: false },
		sourceNode: { type: Object, required: true },
		targetNode: { type: Object, required: true },
		markerEnd: { type: String, required: false },
		selected: { type: Boolean, required: false },
		data: { type: Object, required: false },
	},
	inheritAttrs: false,
	setup(props) {
		let { findEdge, getSelectedNodes } = useVueFlow();

		let marker_end = {
			type: "arrow",
			width: 15,
			height: 15,
			strokeWidth: 1.5,
			color: "#687178",
		};

		let marker_end_primary = {
			type: "arrow",
			width: 11,
			height: 11,
			strokeWidth: 1.7,
			color: "#171717",
		};

		watch(
			() => props.selected,
			(val) => {
				let target_is_action = props.target?.startsWith("action-");
				val && selectAction(target_is_action);
				if (target_is_action) return;
				findEdge(props.id).markerEnd = val ? marker_end_primary : marker_end;
			},
			{ immediate: true }
		);

		function selectAction(target_is_action) {
			let action = target_is_action ? props.targetNode : props.sourceNode;
			if (action.selected) return;
			getSelectedNodes.value?.forEach((node) => (node.selected = false));
			nextTick(() => (action.selected = true));
		}

		const d = computed(() => {
			return getSmoothStepPath({
				sourceX: props.sourceX,
				sourceY: props.sourceY,
				targetX: props.targetX,
				targetY: props.targetY,
				sourceHandle: props.sourceHandle,
				targetHandle: props.targetHandle,
				sourcePosition: props.sourcePosition,
				targetPosition: props.targetPosition,
				targetNode: props.targetNode,
				borderRadius: 30,
			});
		});
		return () => [
			h(SmoothStepEdge, {
				class: "transition-edge",
				id: props.id,
				path: d.value[0],
				markerEnd: props.markerEnd,
			}),
			props.markerEnd === "url(#)" &&
				h(EdgeLabelRenderer, null, () =>
					h(
						"div",
						{
							class: "access nodrag nopan",
							onClick(e) {
								e.stopPropagation();
								selectAction(true);
							},
							style: {
								transform: `translate(-50%, -50%) translate(${d.value[1]}px, ${d.value[2]}px)`,
								borderColor: props.selected ? "var(--primary)" : "var(--gray-600)",
								borderWidth: props.selected ? "1.5px" : "1px",
							},
						},
						[
							h("span", {
								class: "mr-1",
								innerHTML: frappe.utils.icon("users", "sm"),
							}),
							h("span", __(props.targetNode.data.allowed)),
						]
					)
				),
		];
	},
};
