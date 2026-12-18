// Source pages can mount while the bottom bar is still loading the same Vue module.
export const Vue = window.frappe?.Vue ?? (await import("vue"));
const { createApp, h, onMounted, shallowReactive, watch } = Vue;

// Desk keeps pages mounted when hidden. Refresh the component on each visit.
export function on_phone_visit(props, show) {
	onMounted(show);
	watch(() => props.route, show);
}

export function mount_page(component, container, props) {
	const state = shallowReactive(props);
	const app = createApp({ render: () => h(component, state) });
	app.mount(container);
	return state;
}
