<template>
	<div class="flex h-full w-full min-w-0 flex-col gap-5">
		<div class="flex flex-col gap-3">
			<p v-if="isPhone" data-slot="step-count" class="truncate text-base text-ink-gray-5">
				{{ t("Step {0} of {1}", [current + 1, steps.length]) }} ·
				<span class="font-medium text-ink-gray-8">{{ steps[current].label }}</span>
			</p>
			<ol data-slot="steps" class="grid w-full grid-cols-4 gap-1">
				<li
					v-for="(step, index) in steps"
					:key="step.label"
					class="flex min-w-0 flex-col gap-2"
					:aria-current="index === current ? 'step' : undefined"
				>
					<button
						type="button"
						data-slot="step"
						class="group flex w-full min-w-0 flex-col gap-2 rounded text-start focus:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 disabled:cursor-default"
						:class="{ '-my-2.5 py-2.5': isPhone }"
						:disabled="step.locked || index === current"
						@click="goTo(index)"
					>
						<!-- A phone names only the current step, in the line above the bars. -->
						<span
							class="flex min-w-0 items-center gap-1.5 text-base"
							:class="[
								{ 'sr-only': isPhone },
								index === current
									? 'font-medium text-ink-gray-8'
									: step.completed
									? 'text-ink-gray-7 group-enabled:group-hover:text-ink-gray-9'
									: 'text-ink-gray-5 group-enabled:group-hover:text-ink-gray-7',
							]"
						>
							<span class="truncate">{{ step.label }}</span>
						</span>
						<span
							class="block h-1 w-full rounded-7 transition-colors duration-300 motion-reduce:transition-none"
							:class="
								index === current || step.completed
									? 'bg-surface-gray-10'
									: 'bg-surface-gray-2'
							"
						/>
					</button>
				</li>
			</ol>
		</div>

		<div
			v-if="!(loading && isNew)"
			data-slot="body"
			class="flex min-h-0 w-full min-w-0 flex-col"
			:class="
				frameless
					? 'flex-1'
					: 'overflow-hidden rounded-6 border border-outline-gray-2 bg-surface-base'
			"
		>
			<!-- Frameless: the step scrolls on its parent's surface; the -1/+1 keeps focus rings in view. -->
			<div
				data-slot="scroll"
				class="min-h-0 min-w-0 flex-1 overflow-auto"
				:class="frameless ? '-mx-1 -mt-1 px-1 pb-4 pt-1' : 'w-full px-5 py-4'"
			>
				<Alert
					v-if="startError"
					class="mb-4"
					theme="red"
					:title="t('Import could not start')"
					:description="startError"
				/>
				<Transition
					mode="out-in"
					enter-active-class="duration-200 ease-out motion-reduce:duration-0"
					:enter-from-class="`opacity-0 ${forward ? 'translate-x-2' : '-translate-x-2'}`"
					leave-active-class="duration-100 ease-in motion-reduce:duration-0"
					:leave-to-class="`opacity-0 ${forward ? '-translate-x-2' : 'translate-x-2'}`"
				>
					<component
						:is="stepComponents[current]"
						:key="current"
						:dataImport="dataImport"
						:showErrors="current === CONFIG ? showConfigErrors : undefined"
						v-on="stepEvents[current] ?? {}"
					/>
				</Transition>
			</div>

			<ImportStatus
				v-if="!(current === IMPORT && running)"
				:class="frameless ? 'pb-4' : 'px-5 pb-4'"
				:dataImport="dataImport"
			/>

			<div
				data-slot="actions"
				class="flex w-full items-center justify-between gap-2 border-t border-outline-gray-2"
				:class="frameless ? 'pt-4' : 'px-5 py-4'"
			>
				<div>
					<!-- A phone keeps Back as an icon, to leave room for the other buttons. -->
					<Button
						v-if="current !== CONFIG"
						:label="t('Back')"
						v-bind="
							isPhone
								? { icon: 'lucide-arrow-left' }
								: { iconLeft: 'lucide-arrow-left' }
						"
						@click="goTo(current - 1)"
					/>
				</div>
				<div class="flex items-center gap-2">
					<Button
						v-if="showNext"
						:label="t('Next')"
						icon-right="lucide-arrow-right"
						:loading="saving || previewLoading"
						:loading-text="saving ? t('Saving...') : t('Loading preview...')"
						@click="goTo(current + 1)"
					/>
					<Button
						v-if="showImport"
						variant="solid"
						:label="rowsToSkip.length ? t('Skip all and import') : t('Import')"
						:loading="starting || saving || previewLoading"
						:loading-text="previewLoading ? t('Loading preview...') : t('Starting...')"
						@click="skipErrorRowsAndImport"
					/>
					<template v-if="current === IMPORT">
						<Button
							v-if="running"
							:label="t('Cancel Import')"
							icon-left="lucide-x"
							@click="confirmingStop = true"
						/>
						<template v-else-if="isFinished">
							<Button
								v-if="canRetry"
								:variant="retryFirst ? 'solid' : 'outline'"
								:label="t('Retry')"
								icon-left="lucide-refresh-cw"
								:loading="retrying"
								:loading-text="t('Retrying...')"
								@click="retryImport"
							/>
							<Button
								v-if="onNewImport"
								:variant="newImportFirst ? 'solid' : 'outline'"
								:label="t('Start new import')"
								icon-left="lucide-plus"
								@click="onNewImport(doc.reference_doctype)"
							/>
						</template>
					</template>
				</div>
			</div>
		</div>

		<CancelImportConfirm v-model:open="confirmingStop" :onConfirm="stopImport" />
	</div>
</template>

<script setup lang="ts">
import { Alert, Button, toast } from "frappe-ui";
import { computed, ref, watch } from "vue";
import { usePhone } from "../../composables/usePhone";
import CancelImportConfirm from "./CancelImportConfirm.vue";
import ImportStatus from "./ImportStatus.vue";
import { canRetryImport, errorRowNumbers, isImportFinished, skipRows } from "./dataImport";
import ConfigStep from "./steps/ConfigStep.vue";
import FixIssuesStep from "./steps/FixIssuesStep.vue";
import ImportStep from "./steps/ImportStep.vue";
import PreviewStep from "./steps/PreviewStep.vue";
import { t } from "./translate";
import type { StopImportResponse, UseDataImport } from "./useDataImport";
import {
	CONFIG,
	FIX_ISSUES,
	IMPORT,
	PREVIEW,
	canGoToStep,
	isStepCompleted,
	landingStep,
} from "./wizardSteps";

const props = defineProps<{
	dataImport: UseDataImport;
	// No card around the step: it fills the parent's height and the buttons stay at its foot,
	// for a Dialog or a BottomSheet that draws its own surface.
	frameless?: boolean;
	// Props, not emits, so "Go to list" and "Start new import" only show when the app handles them.
	onOpenList?: (doctype: string) => void;
	onNewImport?: (doctype: string) => void;
}>();

const emit = defineEmits<{
	openRecord: [doctype: string, name: string];
	openImports: [doctype: string];
}>();

const openRecord = (doctype: string, name: string) => emit("openRecord", doctype, name);
const openImports = (doctype: string) => emit("openImports", doctype);
// Only the Config and Import steps link back to the app.
const stepEvents: Record<
	number,
	Partial<{
		openImports: typeof openImports;
		openList: (doctype: string) => void;
		openRecord: typeof openRecord;
	}>
> = {
	[CONFIG]: { openImports },
	[IMPORT]: { openRecord, ...(props.onOpenList && { openList: props.onOpenList }) },
};

const {
	doc,
	isNew,
	dirty,
	loading,
	saving,
	hasImportFile,
	previewReady,
	readyPreview,
	previewLoading,
	running,
	importStarted,
	blocked,
	startError,
} = props.dataImport;

const stepComponents = [ConfigStep, PreviewStep, FixIssuesStep, ImportStep];

const current = ref(CONFIG);
// Steps slide in from the side they are on.
const forward = ref(true);
watch(current, (next, previous) => {
	forward.value = next > previous;
});
const isPhone = usePhone();
const confirmingStop = ref(false);
// Saving and asking the server to start; on a developer site the whole run happens in that request.
const starting = ref(false);
// Config marks what is missing once Next is pressed without it.
const showConfigErrors = ref(false);

const stepState = computed(() => ({
	isNew: isNew.value,
	hasImportFile: hasImportFile.value,
	importStarted: importStarted.value,
}));

const steps = computed(() =>
	[t("Config"), t("Map columns"), t("Fix issues"), t("Import")].map((label, index) => ({
		label,
		completed: isStepCompleted(index, current.value, doc.value, stepState.value),
		locked: !canGoToStep(index, current.value, doc.value, stepState.value),
	}))
);

const canImport = computed(
	() => !isNew.value && hasImportFile.value && doc.value.status !== "Success"
);
const showNext = computed(
	() =>
		current.value === CONFIG ||
		current.value === PREVIEW ||
		(current.value === FIX_ISSUES && importStarted.value)
);
const showImport = computed(
	() => current.value === FIX_ISSUES && canImport.value && !importStarted.value
);
const canRetry = computed(() => canRetryImport(doc.value.status));
const isFinished = computed(() => isImportFinished(doc.value.status));
// A timeout may pass on a second try; failed rows fail again until the file is fixed.
const retryFirst = computed(() => doc.value.status === "Timed Out" || !props.onNewImport);
const newImportFirst = computed(() => !canRetry.value || !retryFirst.value);

// Synchronous, so `saving` still tells a first save (stay on the step) from
// another import being opened (go to its landing step).
watch(
	() => doc.value.name,
	() => {
		if (!saving.value) current.value = landingStep(doc.value);
	},
	{ immediate: true, flush: "sync" }
);

watch(blocked, (isBlocked) => {
	if (!isBlocked) return;
	toast.error(t("Import could not start. Please resolve the errors in the import file."));
	current.value = FIX_ISSUES;
});

async function saveIfDirty() {
	if (!dirty.value) return true;
	try {
		await props.dataImport.save();
		return true;
	} catch {
		return false;
	}
}

// Bumped on every step change, so a slow save or preview can't undo a later Back.
let navigation = 0;

/** Back moves freely; going forward saves first and checks the step can open. */
async function goTo(target: number) {
	const move = ++navigation;
	const isLatest = () => move === navigation;
	const from = current.value;
	if (target <= from) {
		current.value = target;
		return;
	}
	// Checked before saving, so a new import is never saved without a file.
	if (
		!doc.value.reference_doctype ||
		!doc.value.import_type ||
		(from <= PREVIEW && !hasImportFile.value)
	) {
		showConfigErrors.value = true;
		current.value = CONFIG;
		return;
	}
	// Map columns shows a skeleton while the file is saved and read, so open it first.
	if (from === CONFIG && target === PREVIEW) current.value = PREVIEW;
	const saved = await saveIfDirty();
	if (!isLatest()) return;
	if (!saved) {
		current.value = from;
		return;
	}

	if (hasImportFile.value && !previewReady.value) {
		await props.dataImport.fetchPreview();
		if (!isLatest()) return;
		if (!previewReady.value) {
			// The Map columns step shows why the preview failed.
			current.value = PREVIEW;
			return;
		}
	}
	if (target === IMPORT && !importStarted.value) {
		toast.warning(t("Start the import before opening the Import step."));
		return;
	}
	current.value = target;
}

// A row error that isn't skipped stops the whole run on the server, so Import skips them.
const rowsToSkip = computed(() => {
	const skipped = new Set(doc.value.skipped_rows.map((row) => Number(row.row_number)));
	return errorRowNumbers(doc.value, readyPreview.value).filter((row) => !skipped.has(row));
});

function skipErrorRowsAndImport() {
	skipRows(doc.value, readyPreview.value, rowsToSkip.value);
	beginImport();
}

// Retry stays on the result until the run reports progress or the import reloads with
// its new result; on a developer site the run finishes inside the start request.
const retrying = ref(false);
// The saved import's `modified` when the run was asked for; null until then.
let retriedFrom: string | null = null;

async function retryImport() {
	retrying.value = true;
	if (!(await saveIfDirty())) return stopRetrying();
	retriedFrom = doc.value.modified ?? "";
	if (!(await props.dataImport.start({ waitForProgress: true }))) stopRetrying();
}

function stopRetrying() {
	retrying.value = false;
	retriedFrom = null;
}

watch([running, blocked, () => doc.value.modified], ([isRunning, isBlocked, modified]) => {
	if (retriedFrom === null) return;
	if (isRunning || isBlocked || (modified ?? "") !== retriedFrom) stopRetrying();
});

/** The run reads the saved import, so unsaved fixes are saved first. */
async function beginImport() {
	starting.value = true;
	try {
		if (!(await saveIfDirty())) return;
		current.value = IMPORT;
		await props.dataImport.start();
		if (startError.value) current.value = FIX_ISSUES;
	} finally {
		starting.value = false;
	}
}

async function stopImport() {
	let response: StopImportResponse | undefined;
	try {
		response = await props.dataImport.stop();
	} catch {
		toast.error(t("Could not stop the import. Please try again."));
		return;
	} finally {
		confirmingStop.value = false;
	}
	if (response?.status === "not_running")
		toast.warning(t("Job was not running; status updated."));
	else toast(t("Job Stopped Successfully"));
}
</script>
