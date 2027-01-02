<template>
	<div class="flex max-w-5xl flex-col gap-6 p-6">
		<!-- A finished import with failed rows, fed by a fake controller, so the
		     story needs no backend. Back to Config calls the server and fails here. -->
		<h3 class="text-xl-semibold text-ink-gray-9">DataImportWizard</h3>

		<div class="flex flex-wrap items-center gap-4">
			<Select v-model="shell" class="w-40" :options="shells" />
			<Switch v-model="frameless" label="Frameless" :disabled="shell === 'Page'" />
		</div>

		<!-- Page: the default card look, content-tall. -->
		<DataImportWizard v-if="shell === 'Page'" :dataImport="dataImport" />

		<Button v-else :label="`Open in a ${shell}`" @click="open = true" />

		<!-- Dialog: a fixed body height for the frameless step to fill. -->
		<Dialog v-model:open="dialogOpen" title="Import leads" size="5xl">
			<div class="flex h-[calc(100dvh-16rem)] flex-col">
				<DataImportWizard :dataImport="dataImport" :frameless="frameless" />
			</div>
		</Dialog>

		<!-- Sheet: what a phone shows; the wizard takes its phone layout below 640px. -->
		<BottomSheet v-model:open="sheetOpen" title="Import leads">
			<div class="flex h-[calc(90dvh-8rem)] flex-col px-4 pb-8">
				<DataImportWizard :dataImport="dataImport" :frameless="frameless" />
			</div>
		</BottomSheet>
	</div>
</template>

<script setup lang="ts">
import { BottomSheet, Button, Dialog, Select, Switch } from "frappe-ui";
import { computed, ref } from "vue";
import DataImportWizard from "../DataImportWizard.vue";
import type { DataImportDoc, DataImportLog } from "../types";
import type { UseDataImport } from "../useDataImport";

const shells = ["Page", "Dialog", "Sheet"];
const shell = ref("Dialog");
const frameless = ref(true);
const open = ref(false);
const dialogOpen = computed({
	get: () => open.value && shell.value === "Dialog",
	set: (value) => (open.value = value),
});
const sheetOpen = computed({
	get: () => open.value && shell.value === "Sheet",
	set: (value) => (open.value = value),
});

const doc = ref<DataImportDoc>({
	doctype: "Data Import",
	name: "CRM Lead Import-00015",
	owner: "Administrator",
	creation: "2026-12-14 12:58:00",
	modified: "2026-12-14 13:02:00",
	modified_by: "Administrator",
	reference_doctype: "CRM Lead",
	import_type: "Insert New Records",
	status: "Partial Success",
	import_file: "/private/files/expo-leads-dec.csv",
	google_sheets_url: null,
	mute_emails: 1,
	submit_after_import: 0,
	use_csv_sniffer: 0,
	custom_delimiters: 0,
	template_warnings: null,
	value_mappings: [],
	skipped_rows: [],
});

const people = ["Maria Lopez", "Ravi Menon", "Chen Wei", "Sara Khan", "Tom Baker", "Ana Silva"];
const logs = ref<DataImportLog[]>(
	people.map((person, index) =>
		index === 3
			? {
					success: 0,
					row_indexes: `[${index + 2}]`,
					messages: JSON.stringify([
						{ message: "'sara@@brightco' is not a valid email" },
					]),
			  }
			: {
					success: 1,
					row_indexes: `[${index + 2}]`,
					docname: `CRM-LEAD-2026-0${1840 + index}`,
					import_action: "Insert",
			  }
	)
);

const fake = {
	doc,
	isNew: computed(() => false),
	dirty: computed(() => false),
	loading: ref(false),
	saving: ref(false),
	hasImportFile: computed(() => true),
	reload: async () => {},
	save: async () => doc.value,
	preview: ref(null),
	previewReady: ref(true),
	readyPreview: ref(null),
	previewLoading: ref(false),
	previewError: ref(null),
	fetchPreview: async () => null,
	refreshGoogleSheet: async () => {},
	running: computed(() => false),
	importStarted: computed(() => true),
	progress: ref(null),
	importStatus: ref({ status: "Partial Success", total_records: 248, success: 231, failed: 17 }),
	blocked: ref(false),
	startError: ref(null),
	start: async () => true,
	stop: async () => ({ status: "success", message: "" }),
	logFilter: ref("all"),
	logs,
	loadLogs: async () => {},
	providerSchema: ref(null),
	doctypeMeta: ref(null),
};
const dataImport = fake as unknown as UseDataImport;
</script>
