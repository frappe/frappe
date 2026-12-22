<template>
	<AppRenderer />
</template>

<script setup lang="ts">
import { onUnmounted, provide, watch } from "vue"
import { START_LOCATION, useRouter, type LocationQuery } from "vue-router"
import AppRenderer from "@/runtime/AppRenderer.vue"
import { islandPath } from "@/runtime/utils/islandRoute"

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

// The host already knows a route it set, including where a redirect took it, so only
// the island's own navigation is reported back.
let hostNavigation: Promise<unknown> | null = null

watch(
	() => islandPath(props),
	(path) => {
		// While a host route loads, a return to the current page must still cancel it.
		if (path === router.currentRoute.value.fullPath && !hostNavigation) return
		const navigation = router.push(path).catch((error) => console.error(error))
		hostNavigation = navigation
		navigation.finally(() => {
			if (hostNavigation === navigation) hostNavigation = null
		})
	},
)

onUnmounted(
	router.afterEach((to, from, failure) => {
		if (failure || from === START_LOCATION || hostNavigation) return
		emit("route", to.path.split("/").filter(Boolean).map(decodeURIComponent), to.query)
	}),
)
</script>
