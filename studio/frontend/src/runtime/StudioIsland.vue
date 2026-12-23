<template>
	<AppRenderer />
</template>

<script setup lang="ts">
import { onUnmounted, provide, watch } from "vue"
import { START_LOCATION, useRouter, type LocationQuery } from "vue-router"
import AppRenderer from "@/runtime/AppRenderer.vue"
import { islandPath, toIslandRoute } from "@/runtime/utils/islandRoute"

defineOptions({ inheritAttrs: false })

const props = defineProps<{
	route?: string[]
	query?: LocationQuery
}>()

const emit = defineEmits<{
	title: [title: string]
	route: [route: string[], query: LocationQuery]
}>()

const router = useRouter()

provide("reportTitle", (title: string) => emit("title", title))

let pendingHostRoute: { path: string } | null = null

watch(
	() => islandPath(props),
	(path) => {
		// While a host route loads, a return to the current page must still cancel it.
		if (path === islandPath(toIslandRoute(router.currentRoute.value)) && !pendingHostRoute) return
		const hostRoute = { path }
		pendingHostRoute = hostRoute
		router
			.push(path)
			.catch((error) => console.error(error))
			.finally(() => {
				if (pendingHostRoute === hostRoute) pendingHostRoute = null
			})
	},
)

onUnmounted(
	router.afterEach((to, from, failure) => {
		if (failure || from === START_LOCATION) return
		const requestedPath = islandPath(toIslandRoute(to.redirectedFrom ?? to))
		const isHostRoute = pendingHostRoute?.path === requestedPath
		pendingHostRoute = null
		if (isHostRoute) return
		const { route, query } = toIslandRoute(to)
		emit("route", route, query)
	}),
)
</script>
