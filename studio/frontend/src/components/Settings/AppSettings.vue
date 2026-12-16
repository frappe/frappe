<template>
	<div v-if="app" class="divide-y divide-outline-gray-1 px-[2px]">
		<div class="flex flex-col gap-6 pb-5">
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
		</div>

		<div class="flex flex-col gap-3 py-5">
			<span class="text-base-medium leading-tighter block text-ink-gray-8">Favicon</span>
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
					<span class="mt-1 text-base leading-5 text-ink-gray-6">
						Appears in the browser tab and as the app's icon on the desktop. Use a square PNG or SVG
					</span>
				</div>
			</div>
		</div>

		<div v-if="isDeveloperMode" class="flex items-center gap-8 py-5">
			<div class="min-w-0 flex-1">
				<div class="text-base-medium leading-tighter block text-ink-gray-8">Export</div>
				<div v-if="app.is_standard && app.frappe_app" class="mt-1 text-base leading-5 text-ink-gray-6">
					Exported to
					<code class="rounded-1 bg-surface-gray-2 px-1 py-0.5 font-mono text-ink-gray-8">
						{{ exportFolder }}
					</code>
				</div>
				<div v-else class="mt-1 text-base leading-5 text-ink-gray-6">Not exported to any Frappe App</div>
			</div>
			<Button label="Edit" @click="showExportDialog = true" />
		</div>

		<div class="flex flex-col gap-3 py-5">
			<span class="text-base-medium leading-tighter block text-ink-gray-8">Data Source Version</span>
			<RadioGroup
				aria-label="Data Source Version"
				orientation="horizontal"
				:modelValue="dataSourceVersion"
				@update:modelValue="(value: string) => update('data_source_version', value)"
			>
				<Radio
					v-for="version in DATA_SOURCE_VERSIONS"
					:key="version.value"
					:value="version.value"
					:description="version.description"
					class="flex-1 basis-0 self-stretch rounded-4 border border-outline-gray-2 p-3 hover:border-outline-gray-3 data-[state=checked]:border-outline-gray-5"
				>
					<template #label>
						<span class="flex h-[21px] items-center gap-2">
							<span class="font-medium text-ink-gray-8">{{ version.value }}</span>
							<Badge v-if="version.recommended" label="Recommended" variant="subtle" theme="gray" size="sm" />
						</span>
					</template>
				</Radio>
			</RadioGroup>
		</div>

		<SettingsRow
			class="!py-5"
			title="Show on Desktop"
			description="Show this app on the desktop and in the app switcher"
		>
			<Switch
				size="sm"
				aria-label="Show on Desktop"
				:modelValue="Boolean(app.show_on_desktop)"
				@update:modelValue="(value: boolean) => update('show_on_desktop', value ? 1 : 0)"
			/>
		</SettingsRow>

		<SettingsRow
			class="!py-5"
			title="Publish as Island"
			description="Let other Frappe apps show this app inside their own pages. Publish a page to apply the change"
		>
			<Switch
				size="sm"
				aria-label="Publish as Island"
				:modelValue="Boolean(app.publish_as_island)"
				@update:modelValue="(value: boolean) => update('publish_as_island', value ? 1 : 0)"
			/>
		</SettingsRow>
		<ExportAppDialog v-if="isDeveloperMode" v-model:showDialog="showExportDialog" />
	</div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue"
import { Badge, Button, FileUploader, Radio, RadioGroup, SettingsRow, Switch, toast } from "frappe-ui"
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
const dataSourceVersion = computed(() => app.value?.data_source_version || "v1")
const DATA_SOURCE_VERSIONS = [
	{ value: "v1", description: "createResource family · works until Frappe v18", recommended: false },
	{ value: "v2", description: "useCall family · calls Frappe API v2", recommended: true },
]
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
