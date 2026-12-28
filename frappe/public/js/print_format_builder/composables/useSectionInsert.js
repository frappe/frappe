import { ref } from "vue";
import { canvas_zoom } from "../utils";

const REACH = 5;
const OPEN_REACH = 12;
const BESIDE_POINTER = 12;

function margins_of({ margin, custom_style }) {
	const { style } = document.createElement("div");
	style.margin = `${margin?.top || 0}px 0 ${margin?.bottom || 0}px`;
	style.cssText += custom_style || "";
	return style;
}

function gap_offset(above, below) {
	if (!above || !below || above.page_break) return "0px";
	const bottom = margins_of(above).marginBottom;
	const top = margins_of(below).marginTop;
	return `calc(max(0px, ${bottom}, ${top}) + min(0px, ${bottom}, ${top}) - ${bottom} - ${top})`;
}

function gap_edges(row, above, below) {
	const edge = row.getBoundingClientRect().top;
	const above_box = above?.querySelector(".page-break-indicator")
		? above
		: above?.firstElementChild;
	return [
		above_box?.getBoundingClientRect().bottom ?? edge,
		below?.firstElementChild.getBoundingClientRect().top ?? edge,
	];
}

export function useSectionInsert({ layout, preview_doc }) {
	const insert_at = ref(null);

	function insert_props(index) {
		if (!preview_doc.value) return {};
		const sections = layout.value.sections;
		return {
			floating: true,
			offset: gap_offset(sections[index - 1], sections[index]),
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
		const zoom = canvas_zoom(currentTarget);
		const sections = currentTarget.querySelectorAll(
			".sections-container .print-format-section-container"
		);
		const [nearest] = [...currentTarget.querySelectorAll(".section-insert")]
			.map((row, index) => {
				const box = row.getBoundingClientRect();
				const [start, end] = gap_edges(row, sections[index - 1], sections[index]);
				const middle = (start + end) / 2;
				const distance = Math.abs(clientY - middle) - Math.abs(end - start) / 2;
				const y = (middle - box.top) / zoom;
				return { index, row, y, distance, x: (clientX - box.left) / zoom };
			})
			.filter(
				({ index, distance }) => distance < (index === open?.index ? OPEN_REACH : REACH)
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
