<template>
	<div
		ref="panel_ref"
		class="pfb-flow"
		:data-flow-embedded="open ? '' : null"
		@flow-open="open_session($event.detail.session)"
	></div>
</template>

<script setup>
import { inject, nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import { read_json, write_json } from "../utils";

const store = inject("$store");
const { open, page, first_message, close } = store.flow;

const panel_ref = ref(null);
const chat_key = `pfb:flow_chat:${store.print_format.value.name}`;
let island = null;

function open_session(session) {
	island.update({ path: `/s/${session}`, asked: session });
}

const take_panel_place = () => window.dispatchEvent(new CustomEvent("flow-embedded"));

onMounted(() => {
	take_panel_place();
	island = frappe.ui.mount_island("frappe.flow.chat", panel_ref.value, {
		panel: "desk",
		path: first_message.value ? "/" : read_json(chat_key, "/"),
		page: page.value,
		message: first_message.value,
		onClose: close,
		onNavigate: (path) => write_json(chat_key, path),
	});
	first_message.value = "";
	island.ready.catch(() => {
		close();
		frappe.show_alert({ message: __("Flow could not start"), indicator: "red" });
	});
});

watch(open, (is_open) => is_open && nextTick(take_panel_place));
watch(page, (value) => island.update({ page: value }));

onUnmounted(() => island.unmount());
</script>

<style scoped>
.pfb-flow {
	height: 100%;
	min-height: 0;
}
</style>
