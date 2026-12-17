import { Handle, useVueFlow } from "@vue-flow/core";
import { h, watch, computed } from "vue";
import { useStore } from "../store.js";

export default {
	props: {
		node: {
			type: Object,
			required: true,
		},
	},
	setup(props) {
		const isValidConnection = ({ source, target }) => {
			if (
				(source.startsWith("action-") && !target.startsWith("action-")) ||
				(!source.startsWith("action-") && target.startsWith("action-")) ||
				(source.startsWith("action-") && target.startsWith("action-"))
			) {
				return false;
			}

			return source !== target;
		};

		let store = useStore();
		const { edges, findNode } = useVueFlow();
		watch(
			() => findNode(props.node.id)?.selected,
			(val) => {
				if (val) store.workflow.selected = props.node;

				let connected_edges = edges.value.filter(
					(edge) => edge.source === props.node.id || edge.target === props.node.id
				);
				connected_edges.forEach((edge) => (edge.selected = val));
			}
		);

		let label = computed(() => findNode(props.node.id)?.data?.action);

		watch(
			() => props.node.data,
			() => {
				store.ref_history.commit();
			},
			{ deep: true }
		);
		return () =>
			h(
				"div",
				{
					class: "node action-node",
					tabindex: "0",
					onClick(e) {
						e.stopPropagation();
						store.workflow.selected = props.node;
					},
				},
				[
					label.value
						? h("div", { class: "node-label" }, __(label.value))
						: h("div", { class: "node-placeholder text-muted" }, __("No Label")),
					...["top", "right", "bottom", "left"].map((position) =>
						h(Handle, {
							key: position,
							class: "handle",
							style: { [position]: "-3px", opacity: 0 },
							type: "source",
							position,
							id: position,
							isValidConnection,
							onClick: (e) => e.stopPropagation(),
						})
					),
				]
			);
	},
};
