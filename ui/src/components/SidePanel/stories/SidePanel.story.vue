<template>
	<div
		class="h-[560px] w-[352px] overflow-y-auto border-l border-outline-gray-1 bg-surface-base"
	>
		<SidePanelSection v-model:open="open.organization" label="Organization Details">
			<template #actions>
				<Button variant="ghost" icon="lucide-pencil" tooltip="Edit fields layout" />
			</template>
			<SidePanelField label="Organization" href="#flash" @open="opened = 'Flash'">
				<TextInput v-model="doc.organization" variant="ghost" />
			</SidePanelField>
			<SidePanelField label="Website" :href="doc.website" external>
				<TextInput v-model="doc.website" variant="ghost" placeholder="Add Website..." />
			</SidePanelField>
			<SidePanelField label="Industry">
				<Select v-model="doc.industry" variant="ghost" :options="industries" />
			</SidePanelField>
			<SidePanelField
				label="Expected Closing Date"
				required
				description="The day the customer is expected to sign."
				:error="!doc.closing"
			>
				<TextInput
					v-model="doc.closing"
					variant="ghost"
					placeholder="Add Expected Closing Date..."
				/>
			</SidePanelField>
			<SidePanelField label="Lost Reason" read-only>
				<div class="px-2 text-base leading-7 text-ink-gray-8">Budget</div>
			</SidePanelField>
		</SidePanelSection>
		<SidePanelSection v-model:open="open.notes" label="Notes">
			<SidePanelField label="Next Step">
				<Textarea v-model="doc.next" variant="ghost" placeholder="Add Next Step..." />
			</SidePanelField>
		</SidePanelSection>
		<p class="px-4 py-3 text-sm text-ink-gray-5">Last open: {{ opened || "none" }}</p>
	</div>
</template>

<script setup lang="ts">
import { reactive, ref } from "vue";
import { Button, Select, Textarea, TextInput } from "frappe-ui";
import SidePanelField from "../SidePanelField.vue";
import SidePanelSection from "../SidePanelSection.vue";

const open = reactive({ organization: true, notes: true });
const opened = ref("");
const industries = ["Technology", "Financial Services", "Advertising", "Healthcare"];
const doc = reactive({
	organization: "Flash Technologies",
	website: "https://flash.com",
	industry: "Technology",
	closing: "",
	next: "Send the revised quote after the pricing call on Thursday.",
});
</script>
