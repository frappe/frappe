import { ref } from "vue";

const REACH = 5;
const OPEN_REACH = 12;
const BESIDE_POINTER = 12;

const margin_of = (section, side) =>
	(!/margin/.test(section?.custom_style) && section?.margin?.[side]) || 0;

export function useSectionInsert({ layout, preview_doc }) {
	const insert_at = ref(null);

	function gap_at(index) {
		const above = layout.value.sections[index - 1];
		const below = layout.value.sections[index];
		const bottom = above?.page_break ? 0 : margin_of(above, "bottom");
		const top = margin_of(below, "top");
		const overlap = Math.min(bottom, top);
		return { overlap, y: (overlap - bottom + top) / 2, height: bottom + top - overlap };
	}

	function insert_props(index) {
		if (!preview_doc.value) return {};
		return {
			floating: true,
			overlap: gap_at(index).overlap,
			at: insert_at.value?.index === index ? insert_at.value : null,
		};
	}

	function on_mousemove(event) {
		if (event.target.closest(".section-insert--open")) return;
		insert_at.value = find_insert(event);
	}

	function find_insert({ buttons, target, currentTarget, clientX, clientY }) {
		if (buttons || !preview_doc.value || target.closest(".pfb-section-chrome")) return null;
		const open = insert_at.value;
		const field = target.closest("[data-field-uid]");
		const reach = field ? Math.min(REACH, field.getBoundingClientRect().height / 3) : REACH;
		const [nearest] = [...currentTarget.querySelectorAll(".section-insert")]
			.map((row, index) => {
				const box = row.getBoundingClientRect();
				const zoom = box.width / row.offsetWidth;
				const { y, height } = gap_at(index);
				const distance = Math.abs(clientY - box.top - y * zoom) - (height * zoom) / 2;
				return { index, row, y, distance, x: (clientX - box.left) / zoom };
			})
			.filter(
				({ index, distance }) => distance < (index === open?.index ? OPEN_REACH : reach)
			)
			.sort((a, b) => a.distance - b.distance);
		if (!nearest) return null;

		const { index, row, y, x } = nearest;
		const width = row.querySelector("button").offsetWidth;
		if (index === open?.index && Math.abs(x - open.x - width / 2) < width) return open;
		const fits = x + BESIDE_POINTER + width <= row.offsetWidth;
		return { index, y, x: fits ? x + BESIDE_POINTER : x - BESIDE_POINTER - width };
	}

	return { insert_at, insert_props, on_mousemove };
}
