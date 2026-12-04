<template>
	<div
		ref="root"
		data-slot="app-password-demo"
		aria-hidden="true"
		class="relative aspect-[920/480] w-full select-none overflow-hidden bg-[--gp-page] font-[Roboto,Arial,sans-serif] text-[--gp-text] [--gp-dialog:#f0f4f9] [--gp-disabled:rgba(31,31,31,.38)] [--gp-faint:rgba(31,31,31,.12)] [--gp-field-hover:#dde3ea] [--gp-field:#e9eef6] [--gp-header:#f0f4f9] [--gp-link:#0b57d0] [--gp-muted:#444746] [--gp-outline:#c4c7c5] [--gp-page:#ffffff] [--gp-selection:#b3d7fe] [--gp-strong:#747775] [--gp-text:#1f1f1f] dark:[--gp-dialog:#2a2b2d] dark:[--gp-disabled:rgba(227,227,227,.38)] dark:[--gp-faint:rgba(227,227,227,.12)] dark:[--gp-field-hover:#3a3b3e] dark:[--gp-field:#333537] dark:[--gp-header:#1e1f21] dark:[--gp-link:#a8c7fa] dark:[--gp-muted:#c4c7c5] dark:[--gp-outline:#444746] dark:[--gp-page:#131313] dark:[--gp-selection:#3a5f86] dark:[--gp-strong:#8e918f] dark:[--gp-text:#e3e3e3]"
	>
		<div
			class="pointer-events-none absolute left-0 top-0 h-[480px] w-[920px] origin-top-left"
			:style="{ transform: `scale(${scale})` }"
		>
			<div
				class="absolute inset-0 will-change-transform"
				:style="{
					transform: `translateY(${-pan}px)`,
					opacity: visible ? 1 : 0,
					transition: 'transform 1600ms cubic-bezier(.65,0,.35,1), opacity 500ms ease',
				}"
			>
				<div class="absolute inset-x-0 top-0 h-[72px] bg-[--gp-header]" />
				<div class="absolute left-[106px] top-[-56px] h-[760px] w-[708px]">
					<p class="absolute left-[24px] top-[74px] text-[28px] leading-9">
						{{ __("App passwords") }}
					</p>
					<p class="absolute left-[24px] top-[144px] w-[560px] text-[16px] leading-6">
						{{
							__(
								"App passwords help you sign into your Google Account on older apps and services that don't support modern security standards."
							)
						}}
					</p>
					<p class="absolute left-[24px] top-[208px] w-[560px] text-[16px] leading-6">
						{{
							__(
								"App passwords are less secure than using up-to-date apps and services that use modern security standards. Before you create an app password, you should check to see if your app needs this in order to sign in."
							)
						}}
						<br />
						<span class="text-[--gp-link]">{{ __("Learn more") }}</span>
					</p>
					<div
						class="absolute left-[24px] top-[328px] w-[660px] rounded-[8px] border border-[--gp-outline] text-[14px] leading-5"
						:class="step.listed ? 'h-[359px]' : 'h-[279px]'"
					>
						<template v-if="step.listed">
							<p
								class="absolute left-[16px] top-[24px] text-[16px] font-medium leading-6"
							>
								{{ __("Your app passwords") }}
							</p>
							<p class="absolute left-[16px] top-[81px] text-[16px] leading-6">
								{{ NAME }}
							</p>
							<p class="absolute left-[293px] top-[83px]">
								{{ __("Created just now") }}
							</p>
							<span class="lucide-trash-2 absolute left-[621px] top-[82px] size-5" />
						</template>
						<p v-else class="absolute left-[16px] top-[26px]">
							{{ __("You don't have any app passwords.") }}
						</p>
						<p
							class="absolute left-[16px] whitespace-nowrap"
							:class="step.listed ? 'top-[142px]' : 'top-[62px]'"
						>
							{{
								__(
									"To create a new app specific password, type a name for it below..."
								)
							}}
						</p>
						<div
							class="absolute left-[16px] h-[56px] w-[626px] rounded-t-[4px] border-b transition-colors duration-200"
							:class="[
								step.listed ? 'top-[163px]' : 'top-[83px]',
								step.focused
									? 'border-b-2 border-[--gp-link] bg-[--gp-field]'
									: 'border-[--gp-muted]',
								!step.focused &&
									(step.fieldHover
										? 'bg-[--gp-field-hover]'
										: 'bg-[--gp-field]'),
							]"
						>
							<template v-if="step.focused">
								<p
									class="absolute left-[16px] top-[8px] text-[12px] leading-4 text-[--gp-link]"
								>
									{{ __("App name") }}
								</p>
								<p
									class="absolute left-[16px] top-[26px] whitespace-pre text-[16px] leading-6"
								>
									{{ typed
									}}<span
										class="inline-block h-[18px] w-px bg-[--gp-link] align-[-3px]"
									/>
								</p>
							</template>
							<p
								v-else
								class="absolute left-[16px] top-[16px] text-[16px] leading-6 text-[--gp-muted]"
							>
								{{ __("App name") }}
							</p>
						</div>
						<span
							class="absolute left-[532px] flex h-[40px] w-[94px] items-center justify-center rounded-full border font-medium transition-colors duration-200"
							:class="[
								step.listed ? 'top-[283px]' : 'top-[203px]',
								typed && !step.dialog
									? 'border-[--gp-strong] text-[--gp-link]'
									: 'border-[--gp-faint] text-[--gp-disabled]',
								step.createHover && !step.dialog && 'bg-[--gp-faint]',
							]"
						>
							{{ __("Create") }}
						</span>
					</div>
				</div>

				<div
					class="absolute inset-x-0 top-0 h-[760px] bg-black/30 transition-opacity duration-300"
					:class="step.dialog ? 'opacity-100' : 'opacity-0'"
				/>
				<div
					class="absolute left-[180px] top-[102px] h-[442px] w-[560px] rounded-[28px] bg-[--gp-dialog] text-[14px] leading-5 transition duration-300 ease-out"
					:class="step.dialog ? 'scale-100 opacity-100' : 'scale-[.96] opacity-0'"
				>
					<p class="absolute left-[24px] top-[24px] text-[24px] leading-8">
						{{ __("Generated app password") }}
					</p>
					<p class="absolute left-[24px] top-[73px] font-medium">
						{{ __("Your app password for your device") }}
					</p>
					<div
						class="absolute left-[24px] top-[93px] flex h-[104px] w-[512px] items-center justify-center rounded-[8px] border border-[--gp-outline] bg-[--gp-page]"
					>
						<span
							class="px-px text-[16px] font-bold leading-[22px] transition-colors duration-150"
							:class="step.selected && 'bg-[--gp-selection]'"
						>
							{{ PASSWORD }}
						</span>
					</div>
					<p class="absolute left-[24px] top-[214px] font-medium">
						{{ __("How to use it") }}
					</p>
					<p class="absolute left-[24px] top-[234px] w-[512px]">
						{{
							__(
								"Go to the settings for your Google Account in the application or device you are trying to set up. Replace your password with the 16-character password shown above."
							)
						}}
						<br />
						{{
							__(
								"Just like your normal password, this app password grants complete access to your Google Account. You won't need to remember it, so don't write it down or share it with anyone."
							)
						}}
					</p>
					<p class="absolute right-[39px] top-[388px] font-medium text-[--gp-link]">
						{{ __("Done") }}
					</p>
				</div>

				<div class="absolute left-[106px] top-[-56px]">
					<span
						ref="pulse"
						class="absolute size-[34px] rounded-full border-2 border-white/90 opacity-0"
					/>
					<svg
						class="absolute left-0 top-0 will-change-transform"
						:style="{
							transform: `translate(${cursor.x}px, ${cursor.y}px)`,
							transition: `transform ${cursor.ms}ms cubic-bezier(.65,0,.35,1)`,
						}"
						width="17"
						height="25"
						viewBox="0 0 17 25"
					>
						<path
							d="M1.5 1.5v18.2l4.4-4.1 2.9 6.7 2.8-1.2-2.8-6.6h6.1z"
							fill="#000"
							stroke="#fff"
							stroke-width="1.4"
							stroke-linejoin="round"
						/>
					</svg>
				</div>
			</div>
		</div>
	</div>
</template>

<script setup lang="ts">
import { useElementSize } from "@vueuse/core";
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { translate as __ } from "../../utils/translate";

const NAME = __("Support Mail");
const PASSWORD = "wkzp rdhn yqbe tmuf";
const START = { x: 560, y: 668, ms: 0 };

type Step = {
	fieldHover?: boolean;
	focused?: boolean;
	createHover?: boolean;
	dialog?: boolean;
	listed?: boolean;
	selected?: boolean;
};

const root = ref<HTMLElement>();
const pulse = ref<HTMLElement>();
const { width } = useElementSize(root);
const scale = computed(() => (width.value || 920) / 920);

const step = ref<Step>({});
const typed = ref("");
const pan = ref(0);
const visible = ref(true);
const cursor = ref(START);

let playing = true;
const STOPPED = Symbol("stopped");
/** Waits `ms`, then ends the loop by throwing if the demo has unmounted meanwhile. */
async function wait(ms: number) {
	await new Promise((resolve) => setTimeout(resolve, ms));
	if (!playing) throw STOPPED;
}

async function move(x: number, y: number, ms: number) {
	cursor.value = { x, y, ms };
	await wait(ms);
}

function click() {
	const el = pulse.value!;
	el.style.left = `${cursor.value.x - 17}px`;
	el.style.top = `${cursor.value.y - 17}px`;
	el.animate?.(
		[
			{ transform: "scale(.3)", opacity: 0.55 },
			{ transform: "scale(1.6)", opacity: 0 },
		],
		{ duration: 450, easing: "ease-out" }
	);
}

async function type(text: string) {
	for (const char of text) {
		typed.value += char;
		await wait(char === " " ? 190 : 120);
	}
}

async function playOnce() {
	step.value = {};
	typed.value = "";
	cursor.value = START;
	visible.value = true;
	await wait(1000);
	pan.value = 80;
	await wait(1600);
	await move(354, 445, 1100);
	step.value = { fieldHover: true };
	await wait(300);
	click();
	step.value = { focused: true };
	await wait(400);
	await type(NAME);
	await wait(400);
	await move(603, 553, 1100);
	step.value = { focused: true, createHover: true };
	await wait(400);
	click();
	await wait(700);
	step.value = { dialog: true };
	await wait(300);
	step.value = { dialog: true, listed: true };
	await wait(600);
	await move(354, 303, 1200);
	click();
	step.value = { dialog: true, listed: true, selected: true };
	await wait(2600);
	pan.value = 0;
	await wait(1600);
	visible.value = false;
	await wait(500);
}

onMounted(async () => {
	if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
		step.value = { dialog: true, listed: true, selected: true };
		pan.value = 80;
		cursor.value = { x: 354, y: 303, ms: 0 };
		return;
	}
	try {
		while (playing) await playOnce();
	} catch (e) {
		if (e !== STOPPED) throw e;
	}
});
onBeforeUnmount(() => (playing = false));
</script>
