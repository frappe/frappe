<!-- Flow's chat on a page of a frappe-ui app, in the app's own Vue tree: the conversation only,
     on the app's theme, dialogs and toasts. The app gives the route as `path` and the chat it asks
     for as `asked`, hears `navigate`, and fills its header from `title` and `actions`. -->
<template>
	<App
		embedded
		:asked="asked"
		@title="emit('title', $event)"
		@actions="emit('actions', $event)"
	/>
</template>

<script setup>
import { provide, shallowReactive, watch } from "vue";
import {
	START_LOCATION,
	createMemoryHistory,
	createRouter,
	routeLocationKey,
	routerKey,
	routerViewLocationKey,
} from "vue-router";

// the chat's own classes only: the island's window-wide rules would restyle the app's menus and
// dialogs
import "@flow/ui-core/chat.css";
import "./lists.css";
import App from "./App.vue";
import { routes } from "./router.js";

const props = defineProps({
	path: { type: String, default: "/" },
	// the chat the page asked for, when that is the route
	asked: { type: String, default: null },
});
const emit = defineEmits(["navigate", "title", "actions"]);

const router = createRouter({ history: createMemoryHistory(), routes });
provideRouter(router);
router.replace(props.path);
router.afterEach((to, from, failure) => failure || emit("navigate", to.fullPath));
watch(
	() => props.path,
	(path) => path !== router.currentRoute.value.fullPath && router.replace(path)
);

// The routes are Flow's, not the app's. What `router.install` gives a whole app goes to this
// subtree only, so `useRouter` and `useRoute` inside the chat get its own router.
function provideRouter(router) {
	const route = {};
	for (const key in START_LOCATION)
		Object.defineProperty(route, key, {
			get: () => router.currentRoute.value[key],
			enumerable: true,
		});
	provide(routerKey, router);
	provide(routeLocationKey, shallowReactive(route));
	provide(routerViewLocationKey, router.currentRoute);
}
</script>
