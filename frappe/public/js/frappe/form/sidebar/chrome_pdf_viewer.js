// Chrome's PDF viewer paints its own dark gray (40) with page shadows and a page can't
// style it. A layer over the viewer repaints those pixels with an SVG filter.
// The viewer is an <embed>, so the page can ask it when the pages are drawn and to print.
const FILTER_ID = "attachment-pdf-backdrop";
// Chrome mirrors the pane past its edge, so runs that end at the edge still match
const PAD = 40;
// a page's shadow is 3-5px wide, more when zoomed in
const SHADOW_STEPS = 3;
// the overlay scrollbar's thumb is drawn over the gray
const SCROLLBAR = 10;
// Chrome caps feMorphology at 256 device pixels, so a longer stretch is done in steps
const MAX_RADIUS = 60;
// Chromium's built-in viewer; Edge ships its own
const VIEWER_ORIGIN = "chrome-extension://mhjfbmdgcfjbbpaeojofohoefgiehjai";
const VIEWER_TIMEOUT = 3000;
const closed_viewers = new WeakSet();

export const has_chrome_pdf_viewer = () => {
	const brands = navigator.userAgentData?.brands?.map((brand) => brand.brand) || [];
	return brands.includes("Chromium") && !brands.includes("Microsoft Edge");
};

/**
 * Calls back with "loaded" once the pages are drawn (`load` fires while the viewer is still
 * black), "failed", "password", or "silent" when the viewer never answers.
 */
export function watch_chrome_pdf(embed, file_size, callback, retry = true) {
	let viewer = null;
	let timeout;
	// the viewer answers only a page that has messaged it, and drops messages sent too early
	const poke = setInterval(() => {
		if (!embed.isConnected) finish();
		else if (!viewer) embed.postMessage({ type: "initialize" });
	}, 100);
	const stop = () => {
		clearInterval(poke);
		clearTimeout(timeout);
		window.removeEventListener("message", on_message);
		if (viewer) closed_viewers.add(viewer);
	};
	const finish = (state) => {
		stop();
		if (embed.isConnected && state) callback(state);
	};
	const on_silent = async () => {
		const state = await read_pdf_end(embed.src, file_size);
		if (viewer) return;
		if (state !== "ok" || !retry || !embed.isConnected)
			return finish(state === "ok" ? "silent" : state);
		// Chrome's viewer sometimes starts stuck and never answers; a new one usually loads
		stop();
		const fresh = embed.cloneNode();
		embed.replaceWith(fresh);
		watch_chrome_pdf(fresh, file_size, callback, false);
	};
	const on_message = (event) => {
		// a previous file's viewer can still send a message after this one opens
		if (event.origin !== VIEWER_ORIGIN || closed_viewers.has(event.source)) return;
		if (!embed.isConnected) return finish();
		viewer = event.source;
		clearTimeout(timeout);
		if (event.data?.type === "passwordPrompted") finish("password");
		if (event.data?.type === "documentLoaded") {
			finish(event.data.load_state === "failed" ? "failed" : "loaded");
		}
	};
	window.addEventListener("message", on_message);
	embed.addEventListener(
		"load",
		() => (timeout = setTimeout(() => !viewer && on_silent(), VIEWER_TIMEOUT)),
		{ once: true }
	);
	embed.addEventListener("error", () => finish("failed"), { once: true });
}

/** A missing file, or a password: Chrome tells nothing about a password PDF opened before. */
async function read_pdf_end(url, file_size) {
	const size = 4096;
	try {
		const small = Number(file_size) > 0 && Number(file_size) <= size;
		let response = await fetch(url, small ? {} : { headers: { Range: `bytes=-${size}` } });
		// Werkzeug refuses a range longer than the file
		if (response.status === 416) response = await fetch(url);
		if (!response.ok) return "failed";
		if (response.status !== 206 && !(Number(response.headers.get("Content-Length")) <= size)) {
			response.body?.cancel();
			return "ok";
		}
		return (await response.text()).includes("/Encrypt") ? "password" : "ok";
	} catch {
		return "ok";
	}
}

export function print_chrome_pdf(embed) {
	embed.postMessage({ type: "print" });
}

export function paint_pdf_backdrop(body) {
	const filter = get_filter();
	const layer = document.createElement("div");
	layer.className = "attachment-preview-pdf-backdrop";
	// under the skeleton, so its fade-in does not mix with the viewer's gray
	body.prepend(layer);

	// runs after layout and before the first paint; reading the size here would force
	// layout and start the viewer while the preview is still being built
	const observer = new ResizeObserver(([entry]) => {
		if (!layer.isConnected) return observer.disconnect();
		// a hidden page has no size
		if (entry.contentRect.width) draw_filter(filter, entry.contentRect);
	});
	observer.observe(layer);
}

function get_filter() {
	const filter = document.getElementById(FILTER_ID);
	if (filter) return filter;

	const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
	svg.setAttribute("class", "attachment-preview-pdf-filter");
	svg.setAttribute("aria-hidden", "true");
	svg.innerHTML = `<filter id="${FILTER_ID}" filterUnits="userSpaceOnUse"
		primitiveUnits="userSpaceOnUse" color-interpolation-filters="sRGB"></filter>`;
	document.body.append(svg);
	return svg.firstElementChild;
}

// Chrome's gray is matched only where it runs to the pane's edge along its row, so a page of
// the same gray is never painted; thin shadows at the edges are matched as long runs there
function draw_filter(filter, { width, height }) {
	const half = width / 2 + 1;
	const area = (x, w, y = -PAD, h = height + 2 * PAD) =>
		`x="${x}" y="${y}" width="${w}" height="${h}"`;
	filter.setAttribute("x", -PAD);
	filter.setAttribute("y", -PAD);
	filter.setAttribute("width", width + 2 * PAD);
	filter.setAttribute("height", height + 2 * PAD);

	// the pane's outer columns can be its border, so they are no barrier, and along the top
	// or bottom they count as part of the shadow's run with the gray beside the pages
	filter.innerHTML = `
		${select_gray(40, 40, "viewer")}
		${select_gray(12, 39, "shadow")}
		${select_gray(12, 46, "dark")}
		<feComponentTransfer in="viewer" ${area(1, width - SCROLLBAR - 1)} result="content">
			<feFuncA type="table" tableValues="1 0" />
		</feComponentTransfer>
		<feMerge ${area(1, width - 2)} result="barrier">
			<feMergeNode in="content" /><feMergeNode in="shadow" />
		</feMerge>
		${reaches_edge("left", -PAD, half + PAD, 1)}
		${reaches_edge("right", width - half, half + PAD, -1)}
		<feMorphology in="dark" operator="erode" radius="0 ${PAD}" ${area(0, 1)}
			result="left-edge" />
		<feMorphology in="dark" operator="erode" radius="0 ${PAD}" ${area(width - 1, 1)}
			result="right-edge" />
		<feFlood ${area(-PAD, PAD + 1)} result="left-side" />
		<feFlood ${area(width - 1, PAD + 1)} result="right-side" />
		<feMerge result="along-top">
			<feMergeNode in="shadow" /><feMergeNode in="left" /><feMergeNode in="right" />
			<feMergeNode in="left-side" /><feMergeNode in="right-side" />
		</feMerge>
		<feMorphology in="along-top" operator="erode" radius="${PAD} 0"
			${area(-PAD, width + 2 * PAD, 0, 1)} result="top-edge" />
		<feMorphology in="along-top" operator="erode" radius="${PAD} 0"
			${area(-PAD, width + 2 * PAD, height - 1, 1)} result="bottom-edge" />
		<feMerge result="seed">
			<feMergeNode in="left" /><feMergeNode in="right" />
			<feMergeNode in="left-edge" /><feMergeNode in="right-edge" />
			<feMergeNode in="top-edge" /><feMergeNode in="bottom-edge" />
		</feMerge>
		${along_shadow()}
		<feMorphology in="reach" operator="dilate" radius="1" result="mask" />
		<feFlood class="attachment-preview-pdf-fill" result="fill" />
		<feComposite in="fill" in2="mask" operator="in" result="backdrop" />
		<feComposite in="backdrop" in2="SourceGraphic" operator="over" />`;

	// the gray grows over the shadow next to it, stopping at the page's edge. Each step reads
	// the one before only once: Chrome works a result out again for every step that reads it.
	function along_shadow() {
		let markup = `<feMerge result="gray-or-shadow">
			<feMergeNode in="viewer" /><feMergeNode in="shadow" />
		</feMerge>`;
		let reach = "seed";
		for (let step = 0; step < SHADOW_STEPS; step++) {
			markup += `<feMorphology in="${reach}" operator="dilate" radius="2" result="grow" />
				<feComposite in="gray-or-shadow" in2="grow" operator="in" result="reach" />`;
			reach = "reach";
		}
		return markup;
	}

	// gray pixels with no barrier between them and the edge: the barrier is moved towards
	// the far side and stretched, so each pixel sees the whole way to the edge
	function reaches_edge(side, x, w, direction) {
		const steps = Math.ceil(w / 2 / MAX_RADIUS);
		const step = Math.ceil(w / 2 / steps);
		const barrier = `${side}-barrier`;
		const stretch = `<feMorphology in="${barrier}" operator="dilate" radius="${step} 0"
			result="${barrier}" />`;
		return `<feOffset in="barrier" dx="${direction * step * steps}" result="${barrier}" />
			${stretch.repeat(steps)}
			<feComposite in="viewer" in2="${barrier}" operator="out" ${area(x, w)} result="${side}" />`;
	}
}

/** Alpha is 1 where all three channels lie in [low, high]. */
function select_gray(low, high, result) {
	const table = Array.from({ length: 256 }, (_, i) => (i >= low && i <= high ? 1 : 0)).join(" ");
	return `<feComponentTransfer in="SourceGraphic" result="${result}-channels">
			<feFuncR type="discrete" tableValues="${table}" />
			<feFuncG type="discrete" tableValues="${table}" />
			<feFuncB type="discrete" tableValues="${table}" />
			<feFuncA type="discrete" tableValues="1 1" />
		</feComponentTransfer>
		<feColorMatrix in="${result}-channels" type="matrix" result="${result}"
			values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  1 1 1 0 -2" />`;
}
