<template>
	<Alert
		v-if="needsViteDevServer"
		class="absolute left-1/2 top-3 z-20 w-max -translate-x-1/2 shadow-md"
		theme="amber"
		title="Scripts and Vue components need the Vite dev server"
		:primaryAction="{ label: `Switch to port ${port}`, onClick: switchPort }"
	/>
</template>

<script setup lang="ts">
import { computed } from "vue"
import { Alert } from "frappe-ui"
import useStudioStore from "@/stores/studioStore"

const store = useStudioStore()
// only the Vite dev server serves a standard app's script and Vue component files
const needsViteDevServer = computed(() => !import.meta.env.DEV && Boolean(store.activeApp?.is_standard))
const port = window.vite_dev_server_port

function switchPort() {
	window.location.port = port
}
</script>
