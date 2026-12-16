<template>
	<div v-if="app" class="flex flex-col gap-6 px-[2px]">
		<div class="flex gap-5">
			<Input
				label="Title"
				:modelValue="app.app_title"
				:hideClearButton="true"
				@update:modelValue="(value: string) => update('app_title', value)"
			/>
			<Input
				type="select"
				label="App Home"
				:options="homeOptions"
				:modelValue="app.app_home"
				@update:modelValue="(value: string) => update('app_home', value)"
			/>
		</div>
		<div class="flex items-start gap-5">
			<Input
				label="Route"
				:description="appURL"
				:modelValue="app.route"
				:hideClearButton="true"
				@update:modelValue="(value: string) => update('route', value)"
			/>
			<AppRenameDialog />
		</div>

		<hr class="w-full border-outline-gray-2" />

		<div class="flex flex-col gap-5">
			<span class="text-md-semibold text-ink-gray-9">Favicon</span>
			<div class="flex flex-1 gap-5">
				<div
					class="flex items-center justify-center rounded-4 border border-outline-gray-1 bg-surface-gray-2 px-20 py-5"
				>
					<img :src="app.favicon || defaultFavicon" alt="App Favicon" class="size-6 rounded-4" />
				</div>
				<div class="flex flex-1 flex-col gap-2">
					<FileUploader
						file-types="image/*"
						:private="false"
						doctype="Studio App"
						:docname="app.name"
						class="text-base"
						@success="(file: FileDoc) => update('favicon', file.file_url)"
					>
						<template #default="{ uploading, progress, openFileSelector }">
							<div class="flex items-end gap-2">
								<Button @click="openFileSelector">
									{{ uploading ? `Uploading ${progress}%` : app.favicon ? "Change" : "Upload" }}
								</Button>
								<Button v-if="app.favicon" @click="update('favicon', '')">Remove</Button>
							</div>
						</template>
					</FileUploader>
					<span class="text-p-sm text-ink-gray-6">
						Appears in the browser tab and as the app's icon on the desktop. Use a square PNG or SVG
					</span>
				</div>
			</div>
		</div>

		<template v-if="isDeveloperMode">
			<hr class="w-full border-outline-gray-2" />
			<div class="flex items-center justify-between gap-5">
				<div class="flex flex-col gap-1.5">
					<span class="text-md-semibold text-ink-gray-9">Export</span>
					<span v-if="app.is_standard && app.frappe_app" class="text-p-sm text-ink-gray-6">
						Exported to
						<code class="rounded-1 bg-surface-gray-2 px-1 py-0.5 font-mono text-ink-gray-8">{{ exportFolder }}</code>
					</span>
					<span v-else class="text-p-sm text-ink-gray-6">Not exported to any Frappe App</span>
				</div>
				<Button label="Edit" @click="showExportDialog = true" />
			</div>
			<ExportAppDialog v-model:showDialog="showExportDialog" />
		</template>

		<hr class="w-full border-outline-gray-2" />

		<div class="flex items-center justify-between gap-5">
			<div class="flex flex-col gap-1.5">
				<span class="text-md-semibold text-ink-gray-9">Data Source Version</span>
				<div class="text-p-sm text-ink-gray-6">
					<p>Frappe UI data sources:</p>
					<p>
						v1: createResource, createListResource and createDocumentResource that call frappe.client
						(removed in vFrappe 18)
					</p>
					<p>v2: useCall, useList and useDoc objects that call API v2</p>
				</div>
			</div>
			<TabButtons
				aria-label="Data Source Version"
				:options="[
					{ label: 'v1', value: 'v1' },
					{ label: 'v2', value: 'v2' },
				]"
				:modelValue="app.data_source_version || 'v1'"
				@update:modelValue="(value: string) => update('data_source_version', value)"
			/>
		</div>

		<hr class="w-full border-outline-gray-2" />

		<div class="flex items-center justify-between gap-5">
			<div class="flex flex-col gap-1.5">
				<span class="text-md-semibold text-ink-gray-9">Show on Desktop</span>
				<span class="text-p-sm text-ink-gray-6">Show this app on the desktop and in the app switcher</span>
			</div>
			<Switch
				size="sm"
				aria-label="Show on Desktop"
				:modelValue="Boolean(app.show_on_desktop)"
				@update:modelValue="(value: boolean) => update('show_on_desktop', value ? 1 : 0)"
			/>
		</div>

		<div class="flex items-center justify-between gap-5">
			<div class="flex flex-col gap-1.5">
				<span class="text-md-semibold text-ink-gray-9">Publish as Island</span>
				<span class="text-p-sm text-ink-gray-6">
					Let other Frappe apps show this app inside their own pages. Publish a page to apply the change
				</span>
			</div>
			<Switch
				size="sm"
				aria-label="Publish as Island"
				:modelValue="Boolean(app.publish_as_island)"
				@update:modelValue="(value: boolean) => update('publish_as_island', value ? 1 : 0)"
			/>
		</div>
	</div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue"
import { Button, FileUploader, Switch, TabButtons, toast } from "frappe-ui"
import Input from "@/components/Input.vue"
import AppRenameDialog from "@/components/Settings/AppRenameDialog.vue"
import ExportAppDialog from "@/components/ExportAppDialog.vue"
import useStudioStore from "@/stores/studioStore"
import { scrub } from "@/utils/helpers"
import defaultFavicon from "/favicon.png"

type FileDoc = { file_url: string }

const store = useStudioStore()
const app = computed(() => store.activeApp)
const appURL = computed(() => `${window.location.origin}/${app.value?.route}`)
const homeOptions = computed(() =>
	Object.values(store.appPages).map((page) => ({ label: page.page_title, value: page.name })),
)
const isDeveloperMode = Boolean(window.is_developer_mode)
const showExportDialog = ref(false)
const exportFolder = computed(() => `${app.value?.frappe_app}/studio/${scrub(app.value?.app_name || "")}`)

const FIELD_LABELS = {
	app_title: "Title",
	route: "Route",
	app_home: "App Home",
	favicon: "Favicon",
	show_on_desktop: "Show on Desktop",
	publish_as_island: "Publish as Island",
	data_source_version: "Data Source Version",
}

function update(field: keyof typeof FIELD_LABELS, value: string | number) {
	const label = FIELD_LABELS[field]
	store
		.updateActiveApp(field, value)
		.then(() => toast.success(`${label} saved`))
		.catch((error: any) => {
			toast.error(`Could not save ${label}`, { description: error?.messages?.join(", ") || error?.message })
		})
}
</script>
