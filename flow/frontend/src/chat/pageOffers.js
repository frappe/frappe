import { computed, nextTick, onMounted, ref, watch } from "vue";

// What the page around the chat offers it: `context` names the page in a new chat's first message,
// `blocks` ({ name, label, ideas }) are its selected parts, attached as quotes, and `ideas` are
// what to ask of an empty chat. `message` is the first message of a chat the page started.
export function usePageOffers({ store, page, message, composer, ready }) {
	const quotes = computed(() => store.state.quotes);
	const empty = computed(() => !store.state.sessionId && !store.state.conversation.sending.length);
	const busy = computed(
		() => store.state.conversation.running || store.state.conversation.sending.length > 0
	);

	const attached = ref(new Map());
	const offers = computed(() =>
		(page.value?.blocks ?? []).filter((block) => !quotes.value.includes(block.label))
	);
	const blockIdeas = computed(() => {
		if (busy.value) return [];
		const last = quotes.value.findLast((quote) => attached.value.has(quote));
		return last ? attached.value.get(last) : [];
	});
	const pageIdeas = computed(() =>
		empty.value && !blockIdeas.value.length ? page.value?.ideas ?? [] : []
	);

	function attach(block) {
		attached.value.set(block.label, block.ideas);
		store.addQuote(block.label);
	}
	function pick(idea) {
		const draft = composer.value.text.trim();
		composer.value.prefill(draft ? `${draft}\n${idea}` : idea);
	}

	const addContext = () => {
		if (empty.value && page.value?.context) store.addQuote(page.value.context);
	};
	onMounted(addContext);
	watch(
		() => store.state.sessionId,
		() => nextTick(addContext),
		{ flush: "post" }
	);

	let first = message;
	watch(
		ready,
		async (isReady) => {
			if (!isReady || !first) return;
			const text = first;
			first = null;
			await nextTick();
			composer.value.prefill(text);
			await composer.value.submit();
		},
		{ immediate: true }
	);

	return { offers, blockIdeas, pageIdeas, attach, pick };
}
