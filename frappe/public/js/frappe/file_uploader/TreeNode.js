export default function makeTreeNode(Vue, createPopper) {
	const { h, ref, computed, onUnmounted } = Vue;
	const TreeNode = {
		props: {
			node: Object,
			selected_node: Object,
		},
		emits: ["node-click", "load-more"],
		setup(props, { emit }) {
			// computed

			let icon = computed(() => {
				let icons = {
					open: frappe.utils.icon("folder-open", "md"),
					closed: frappe.utils.icon("folder", "md"),
					leaf: frappe.utils.icon("dot", "md"),
					search: frappe.utils.icon("search"),
				};

				if (props.node.by_search) return icons.search;
				if (props.node.is_leaf) return icons.leaf;
				if (props.node.open) return icons.open;
				return icons.closed;
			});

			let open_file = (filename) => {
				return frappe.utils.get_form_link("File", filename);
			};

			const reference = ref(null);
			const popover = ref(null);
			let isOpen = ref(false);

			let popper = ref(null);

			function setupPopper() {
				if (!popper.value) {
					popper.value = createPopper(reference.value, popover.value, {
						placement: "top",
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

			let hoverTimer = null;
			let leaveTimer = null;

			function onMouseover() {
				if (!popover.value) return;
				leaveTimer && clearTimeout(leaveTimer) && (leaveTimer = null);
				hoverTimer && clearTimeout(hoverTimer);
				hoverTimer = setTimeout(() => {
					isOpen.value = true;
					setupPopper();
				}, 800);
			}
			function onMouseleave() {
				hoverTimer && clearTimeout(hoverTimer) && (hoverTimer = null);
				leaveTimer && clearTimeout(leaveTimer);
				leaveTimer = setTimeout(() => {
					isOpen.value = false;
				}, 100);
			}
			onUnmounted(() => {
				clearTimeout(hoverTimer);
				clearTimeout(leaveTimer);
				popper.value?.destroy();
			});
			return () => {
				const { node, selected_node } = props;
				return h("div", { class: ["tree-node", { opened: node.open }] }, [
					h(
						"span",
						{
							ref: reference,
							class: ["tree-link", { active: node.value === selected_node.value }],
							onClick: () => emit("node-click", node),
							disabled: node.fetching,
							onMouseover,
							onMouseleave,
						},
						[
							h("div", { innerHTML: icon.value }),
							h("a", { class: "tree-label" }, node.label),
							node.is_leaf &&
								h("a", {
									href: open_file(node.value),
									target: "_blank",
									disabled: node.fetching,
									class: "file-doc-link ml-2",
									innerHTML: frappe.utils.icon("external-link", "sm"),
									onClick: (e) => e.stopPropagation(),
								}),
						]
					),
					node.file_url &&
						frappe.utils.is_image_file(node.file_url) &&
						h("div", [
							h(
								"div",
								{
									class: "popover",
									ref: popover,
									role: "tooltip",
									style: { display: isOpen.value ? "" : "none" },
								},
								[h("img", { src: node.file_url })]
							),
						]),
					h(
						"ul",
						{ class: "tree-children", style: { display: node.open ? "" : "none" } },
						[
							...node.children.map((child) =>
								h(TreeNode, {
									key: child.value,
									node: child,
									selected_node,
									onNodeClick: (n) => emit("node-click", n),
									onLoadMore: (n) => emit("load-more", n),
								})
							),
							node.has_more_children &&
								h(
									"button",
									{
										class: "btn btn-xs btn-load-more",
										onClick: () => emit("load-more", node),
										disabled: node.children_loading,
									},
									node.children_loading ? __("Loading...") : __("Load more")
								),
						]
					),
				]);
			};
		},
	};
	return TreeNode;
}
