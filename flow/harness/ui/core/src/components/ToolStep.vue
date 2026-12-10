<template>
	<div>
		<NativeTag
			:tag="expandable || link ? 'button' : 'div'"
			class="flex w-full items-baseline gap-2.5 py-1.5 text-left"
			:class="[expandable || link ? 'group cursor-pointer' : '', live ? 'flow-tool-live' : '']"
			@click="link ? flow.openSubagent(subagentId(step.call)) : expandable && (open = !open)"
		>
			<!-- the icon gives way to a chevron on hover, and to the turned chevron while open -->
			<span class="relative size-3.5 flex-none self-center text-ink-gray-5">
				<span
					class="size-3.5 transition-opacity"
					:class="[icon, open ? 'opacity-0' : expandable || link ? 'group-hover:opacity-0' : '']"
					aria-hidden="true"
				/>
				<span
					v-if="expandable || link"
					class="lucide-chevron-right absolute inset-0 size-3.5 transition-[opacity,transform]"
					:class="open ? 'rotate-90 opacity-100' : 'opacity-0 group-hover:opacity-100'"
					aria-hidden="true"
				/>
			</span>
			<!-- one sentence in one colour: what ran, on what, and what came of it -->
			<span class="flex min-w-0 items-baseline text-base text-ink-gray-6 group-hover:text-ink-gray-8">
				<span class="min-w-0 truncate">
					<template v-if="displaySegments.length">
						<span
							v-for="(segment, j) in displaySegments"
							:key="j"
							:class="
								segment.sep
									? 'text-ink-gray-4'
									: step.call.name === 'bash' && segment.arg === 'command'
										? 'font-mono text-sm'
										: ''
							"
						>{{ segment.text }}</span>
					</template>
					<template v-else>
						<span>{{ label }}</span>
						<template v-if="subject">
							<span class="text-ink-gray-4"> · </span>
							<span :class="step.call.name === 'bash' || meta.codeSubject ? 'font-mono text-sm' : ''">{{ subject }}</span>
						</template>
					</template>
				</span>
				<!-- edits get a Codex-style colored diffstat; everything else the plain stat. Beside
				     the text that shortens, not in it: a long row still says it failed -->
				<span v-if="diffStat" class="flex-none">
					<span class="whitespace-pre text-ink-gray-4"> · </span>
					<span class="font-mono text-ink-green-6">+{{ diffStat.added }}</span>
					<span class="ml-1 font-mono text-ink-red-6">-{{ diffStat.removed }}</span>
				</span>
				<span v-else-if="rowStat" class="flex-none">
					<span class="whitespace-pre text-ink-gray-4"> · </span>
					<span :class="statClass">{{ rowStat }}</span>
				</span>
			</span>
		</NativeTag>

		<div
			v-if="open && expandable"
			ref="payloadEl"
			class="mb-1.5 overflow-hidden rounded-[10px] border border-outline-gray-1 bg-surface-base"
		>
			<div v-if="meta.argsComponent && !resultView" class="border-b border-outline-gray-1">
				<component :is="meta.argsComponent" :arguments="args" />
			</div>
			<!-- a call the user denied, cancelled, or redirected -->
			<div v-if="decision" class="px-3 py-2.5">
				<div class="text-sm-medium" :class="statClass">{{ decisionTitle }}</div>
				<div v-if="decision.user_feedback" class="mt-1 text-sm leading-relaxed text-ink-gray-6">
					“{{ decision.user_feedback }}”
				</div>
			</div>

			<component :is="resultView" v-else-if="resultView" :arguments="args" :result="step.result" />

			<div v-else-if="webResults" class="flex max-h-[260px] flex-col gap-3 overflow-auto px-3 py-2.5">
				<div v-for="(hit, i) in webResults" :key="i" class="min-w-0">
					<a
						:href="hit.url"
						target="_blank"
						rel="noopener noreferrer"
						class="block truncate text-sm-medium text-ink-gray-8 hover:underline"
					>{{ hit.title || hit.url }}</a>
					<div class="truncate text-xs text-ink-gray-4">{{ pageName(hit.url) }}</div>
					<div v-if="hit.snippet" class="mt-0.5 line-clamp-3 text-sm leading-relaxed text-ink-gray-6">{{ hit.snippet }}</div>
				</div>
			</div>

			<template v-else-if="step.result">
				<div class="flex items-center gap-2 border-b border-outline-gray-1 px-3 py-1.5">
					<span class="min-w-0 flex-1 truncate text-xs text-ink-gray-4">{{ panelNote }}</span>
					<span v-if="duration" class="flex-none font-mono text-xs text-ink-gray-5">{{ duration }}</span>
					<span
						v-if="exitChip"
						class="flex-none rounded-4 px-1.5 py-px font-mono text-xs-medium"
						:class="failed ? 'bg-surface-red-1 text-ink-red-6' : 'bg-surface-green-1 text-ink-green-6'"
					>{{ exitChip }}</span>
					<CopyButton
						:text="diffLines ? details.diff : output"
						class="-my-0.5"
					/>
				</div>
				<pre
					v-if="diffLines"
					class="m-0 grid max-h-[260px] overflow-auto py-2 font-mono text-sm leading-[1.7]"
				><span
					v-for="(line, i) in diffLines"
					:key="i"
					class="block px-3.5"
					:class="lineClass(line)"
				>{{ line }}</span></pre>
				<pre
					v-else
					class="m-0 max-h-[200px] overflow-y-auto whitespace-pre-wrap break-words px-3 py-2 font-mono text-sm leading-[1.65] text-ink-gray-6"
				>{{ output }}</pre>
			</template>

			<pre
				v-else-if="command"
				class="m-0 max-h-[200px] overflow-y-auto whitespace-pre-wrap break-words px-3 py-2 font-mono text-sm leading-[1.65] text-ink-gray-6"
			>$ {{ command }}</pre>
		</div>
	</div>
</template>

<script setup>
import { computed, inject, ref, watch } from "vue"

import { usePanelOpen } from "../panels.js"
import {
	compactDisplayText,
	liveLabelText,
	pageName,
	stepDecision,
	stepIcon,
	stepLabel,
	stepStat,
	stepSubject,
	subagentId,
} from "../transcript.js"
import { __ } from "../translate.js"
import CopyButton from "./CopyButton.vue"
import NativeTag from "./NativeTag.js"

const props = defineProps({
	step: { type: Object, required: true },
	// this step is the one executing right now — its row carries the sweep
	live: { type: Boolean, default: false },
})

const open = usePanelOpen(() => props.step.call.id)

const flow = inject("flow", null)
const cwd = computed(() => flow?.state?.session?.config?.cwd ?? null)

// a page reads by its host and path, as a file does by its name; a " · " in the template is a faint separator
const displaySegments = computed(() =>
	(props.step.call.display ?? []).flatMap((segment) => {
		if (!segment.arg) return segment.text.split(/( · )/).filter(Boolean).map((text) => ({ text, sep: text === " · " }))
		const page = props.step.call.name === "web_fetch" && segment.arg === "url"
		return { ...segment, text: page ? pageName(segment.text) : compactDisplayText(segment.text, cwd.value) }
	}),
)

// a host describes its own tools; the daemon's have display segments or defaults
const args = computed(() => props.step.call.arguments ?? props.step.call.args ?? {})
const meta = computed(() => {
	const call = props.step.call
	return flow?.options?.presentTool?.(call.name, args.value, props.step.result) ?? {}
})
const icon = computed(() => meta.value.icon ?? stepIcon(props.step.call.name))
const label = computed(() => meta.value.label ?? stepLabel(props.step.call.name))
const subject = computed(() =>
	compactDisplayText(meta.value.subject ?? stepSubject(props.step.call), cwd.value),
)
// the whole command, once its call has streamed in: the row opens to it before its output lands
const command = computed(() =>
	props.step.call.name === "bash" && !props.step.streaming ? (args.value.command ?? "") : "",
)
const failed = computed(() => props.step.result?.is_error === true)
const details = computed(() => props.step.result?.details ?? {})
const output = computed(() => props.step.result?.content ?? "")

// a sub-agent's row opens the child's thread in the workspace panel instead of a
// dropdown, unless the host has no panel or the call was refused before any child ran
const link = computed(
	() =>
		props.step.call.name === "subagent" &&
		flow?.options?.workspace !== false &&
		(!props.step.result || "end_reason" in details.value),
)

const decision = computed(() => stepDecision(props.step.result))
const decisionTitle = computed(
	() =>
		({
			denied: __("Denied by user"),
			cancelled: __("Cancelled by user"),
			redirect: __("User asked for changes"),
		})[decision.value?.status] ?? "",
)

const stat = computed(() => {
	if (props.step.aborted && !props.step.result) return __("aborted")
	// a running sub-agent's row carries what the child is doing right now
	const child = props.step.subagent
	if (child?.running && !props.step.result) return liveLabelText(child.liveLabel) ?? __("Working")
	// a host describes its own tool, like icon and label — but what the user decided
	// about the call outranks anything the tool says about itself
	if (decision.value) return stepStat(props.step)
	return meta.value.stat || stepStat(props.step) || ""
})
// the row names only what needs a look (a failure, a decision, a stop, a non-zero exit) and a
// sub-agent's state; counts stay in the result
const rowStat = computed(() => {
	const notable =
		decision.value ||
		failed.value ||
		props.step.call.name === "subagent" ||
		(props.step.aborted && !props.step.result) ||
		(details.value.exit_code ?? 0) !== 0
	// an error has no count of its own, so a failed call says so
	const text = notable ? stat.value || (failed.value ? __("failed") : "") : ""
	// a status reads as a word ("Failed"); a sub-agent's agent keeps its name as written
	return text && props.step.call.name !== "subagent" ? text[0].toUpperCase() + text.slice(1) : text
})
const statClass = computed(() => {
	// red-5: calmer than red-6 on a dark page, the same red on a light one
	if (decision.value) return decision.value.status === "redirect" ? "text-ink-amber-6" : "text-ink-red-5"
	return failed.value ? "text-ink-red-5" : "text-ink-gray-4"
})

const resultView = computed(() =>
	meta.value.resultComponent && props.step.result && !failed.value && !decision.value
		? meta.value.resultComponent
		: null,
)

// a search's hits, each a page to open
const webResults = computed(() =>
	props.step.call.name === "web_search" && Array.isArray(details.value.results) && details.value.results.length
		? details.value.results
		: null,
)

const diffLines = computed(() =>
	typeof details.value.diff === "string" && details.value.diff ? details.value.diff.split("\n") : null,
)

// lines added/removed, from the server's authoritative count (absent on old
// rows and on decision envelopes, which have no details)
const diffStat = computed(() => {
	const d = details.value
	if (d.lines_added === undefined && d.lines_removed === undefined) return null
	return { added: d.lines_added ?? 0, removed: d.lines_removed ?? 0 }
})

// dumping file contents inline is noise; expand only where the payload is the
// point (command output, search hits, diffs, custom tool results) or the user
// intervened — a host describing its own tool decides for that tool instead
// expanding near the bottom edge would reveal the payload off-screen;
// nudge it into view (no-op when it is already visible)
const payloadEl = ref(null)
watch(payloadEl, (el) => el?.scrollIntoView({ block: "nearest", behavior: "smooth" }))

const expandable = computed(() => {
	if (link.value) return false
	if (failed.value || decision.value) return true
	if (meta.value.expandable === false) return false
	if (command.value) return true
	// its arguments may still be streaming in: the row opens once the call has ended
	if (!props.step.result && !props.step.aborted) return false
	if (meta.value.argsComponent) return true
	if (!props.step.result) return false
	if (diffLines.value || resultView.value || webResults.value) return true
	if (["read", "write", "edit", "web_fetch"].includes(props.step.call.name)) return false
	return !!output.value
})

const duration = computed(() =>
	details.value.duration_seconds != null ? `${details.value.duration_seconds.toFixed(2)}s` : "",
)
const exitChip = computed(() =>
	details.value.exit_code != null ? __("exit {0}", [details.value.exit_code]) : "",
)
const panelNote = computed(() => {
	if (diffLines.value) {
		const n = details.value.edits
		if (n == null) return __("diff")
		return n === 1 ? __("1 edit") : __("{0} edits", [n])
	}
	const parts = []
	if (details.value.total_lines != null) parts.push(__("{0} lines", [details.value.total_lines]))
	if (details.value.matches != null) parts.push(__("{0} matches", [details.value.matches]))
	if (details.value.truncation?.truncated) parts.push(__("truncated"))
	if (details.value.full_output_path) parts.push(__("full output: {0}", [details.value.full_output_path]))
	return parts.join(" · ") || __("output")
})

function lineClass(line) {
	if (line.startsWith("+")) return "bg-surface-green-1 text-ink-green-6"
	if (line.startsWith("-")) return "bg-surface-red-1 text-ink-red-6"
	if (line.startsWith("@@")) return "text-ink-gray-4"
	return "text-ink-gray-6"
}
</script>
