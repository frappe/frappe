const MAX_SCALE = 4;
const STEP = 1.5;
const DOUBLE_TAP_MS = 300;
// a second tap farther away than this is a new tap, not a double-tap
const DOUBLE_TAP_PX = 40;
// what a press inside the scroll bar's strip counts as, for bars drawn over the image
const SCROLLBAR_PX = 16;

/**
 * Zoom and pan for an image in the preview. It opens fitted to the pane and is never blown up
 * past its real size at fit. Click (or double-tap) zooms in at that spot and back to fit;
 * Ctrl/⌘ + scroll, a trackpad or touch pinch zoom at the pointer; dragging moves it around.
 */
export default class ImageZoom {
	constructor(body, img) {
		this.img = img;
		this.pointers = new Map();
		this.$viewport = $(`<div class="attachment-preview-image" tabindex="0"
			aria-label="${frappe.utils.escape_html(img.alt)}">
			<div class="attachment-preview-image-stage"></div>
		</div>`);
		this.stage = this.$viewport.children()[0];
		this.viewport = this.$viewport[0];
		this.stage.append(img);
		this.$viewport.appendTo(body);
		this.make_controls().appendTo(body);
		$(body).data("image_zoom", this);

		if (img.complete && img.naturalWidth) this.setup();
		else img.addEventListener("load", () => this.setup(), { once: true });
	}

	setup() {
		if (!this.img.naturalWidth || !this.img.naturalHeight) return;
		this.fit = this.get_fit();
		this.set_scale(this.fit);
		this.bind_events();
		new ResizeObserver((entries, observer) => {
			if (!this.viewport.isConnected) return observer.disconnect();
			const at_fit = this.scale === this.fit;
			this.fit = this.get_fit();
			this.set_scale(at_fit ? this.fit : Math.max(this.scale, this.fit));
		}).observe(this.viewport);
	}

	make_controls() {
		const ghost = (opts) => frappe.ui.button({ variant: "ghost", ...opts });
		this.$zoom_out = ghost({
			icon: "minus",
			title: __("Zoom out"),
			css_class: "attachment-preview-zoom-out",
			onclick: () => this.step(-1),
		});
		this.$level = ghost({
			label: "100%",
			title: __("Fit to pane"),
			css_class: "attachment-preview-zoom-level",
			onclick: () => this.zoom_to(this.fit),
		}).attr("aria-label", __("Fit to pane"));
		this.$zoom_in = ghost({
			icon: "plus",
			title: __("Zoom in"),
			css_class: "attachment-preview-zoom-in",
			onclick: () => this.step(1),
		});
		this.$controls = $(`<div class="attachment-preview-zoom hidden"></div>`).append(
			this.$zoom_out,
			this.$level,
			this.$zoom_in
		);
		return this.$controls;
	}

	/** +, = and - zoom, 0 fits. Returns true when it used the key. */
	on_key(event) {
		if (!this.can_zoom()) return false;
		if (["+", "="].includes(event.key)) this.step(1);
		else if (event.key === "-") this.step(-1);
		else if (event.key === "0") this.zoom_to(this.fit);
		else return false;
		return true;
	}

	/** A small image is shown at its real size and does not zoom. */
	can_zoom() {
		return this.fit < 1;
	}

	get_fit() {
		const style = getComputedStyle(this.stage);
		const pad_x = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
		const pad_y = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
		const { clientWidth: width, clientHeight: height } = this.viewport;
		return Math.min(
			1,
			(width - pad_x) / this.img.naturalWidth,
			(height - pad_y) / this.img.naturalHeight
		);
	}

	step(direction) {
		this.zoom_to(this.scale * (direction > 0 ? STEP : 1 / STEP));
	}

	/** Zooms keeping the image point under (x, y), in viewport pixels, where it is. */
	zoom_to(scale, x = this.viewport.clientWidth / 2, y = this.viewport.clientHeight / 2) {
		const { img, viewport } = this;
		const fx = (viewport.scrollLeft + x - img.offsetLeft) / img.offsetWidth;
		const fy = (viewport.scrollTop + y - img.offsetTop) / img.offsetHeight;
		this.set_scale(scale);
		viewport.scrollLeft = img.offsetLeft + fx * img.offsetWidth - x;
		viewport.scrollTop = img.offsetTop + fy * img.offsetHeight - y;
	}

	set_scale(scale) {
		this.scale = Math.min(MAX_SCALE, Math.max(this.fit, scale));
		if (Math.abs(this.scale - this.fit) < 0.001) this.scale = this.fit;
		const zoomed = this.scale > this.fit;
		this.stage.style.setProperty("--image-width", `${this.img.naturalWidth * this.scale}px`);
		this.stage.style.setProperty("--image-height", `${this.img.naturalHeight * this.scale}px`);
		this.stage.classList.add("ready");
		this.viewport.classList.toggle("zoomed", zoomed);
		this.viewport.classList.toggle("can-zoom", this.can_zoom());

		this.$controls.toggleClass("hidden", !this.can_zoom()).toggleClass("at-fit", !zoomed);
		this.$level.find(".es-button__label").text(`${Math.round(this.scale * 100)}%`);
		const had_focus = document.activeElement;
		this.$zoom_out.prop("disabled", !zoomed);
		this.$zoom_in.prop("disabled", this.scale >= MAX_SCALE);
		// a button that turns disabled drops the focus
		if ([this.$zoom_out[0], this.$zoom_in[0]].includes(had_focus) && had_focus.disabled) {
			this.$level[0].focus();
		}
	}

	/** Where a click or double-tap zooms to: the real size, at most three steps up on a phone. */
	get_zoom_in_scale(pointer_type) {
		return pointer_type === "touch" ? Math.min(1, this.fit * 3) : 1;
	}

	toggle_at(event) {
		if (!this.can_zoom()) return;
		const { x, y } = this.point(event);
		if (this.scale > this.fit) this.zoom_to(this.fit, x, y);
		else
			this.zoom_to(
				Math.min(1, Math.max(this.get_zoom_in_scale(event.pointerType), this.fit * STEP)),
				x,
				y
			);
	}

	point({ clientX, clientY }) {
		const rect = this.viewport.getBoundingClientRect();
		return { x: clientX - rect.left, y: clientY - rect.top };
	}

	on_scrollbar(event) {
		const { viewport } = this;
		const { x, y } = this.point(event);
		return (
			(viewport.scrollHeight > viewport.clientHeight &&
				x >= viewport.clientWidth - SCROLLBAR_PX) ||
			(viewport.scrollWidth > viewport.clientWidth &&
				y >= viewport.clientHeight - SCROLLBAR_PX)
		);
	}

	bind_events() {
		const { viewport } = this;
		viewport.addEventListener(
			"wheel",
			(event) => {
				if ((!event.ctrlKey && !event.metaKey) || !this.can_zoom()) return;
				event.preventDefault();
				const { x, y } = this.point(event);
				this.zoom_to(this.scale * Math.pow(2, -event.deltaY / 200), x, y);
			},
			{ passive: false }
		);
		// Safari sends a trackpad pinch as gesture events, not as Ctrl + wheel; on iOS a
		// touch pinch sends them too, and the pointers already zoom it
		viewport.addEventListener("gesturestart", (event) => {
			event.preventDefault();
			if (!this.can_zoom() || this.pointers.size > 1) return;
			this.gesture_scale = this.scale;
		});
		viewport.addEventListener("gesturechange", (event) => {
			event.preventDefault();
			if (!this.gesture_scale || this.pointers.size > 1) return;
			const { x, y } = this.point(event);
			this.zoom_to(this.gesture_scale * event.scale, x, y);
		});
		viewport.addEventListener("gestureend", () => (this.gesture_scale = null));

		viewport.addEventListener("pointerdown", (event) => this.on_pointer_down(event));
		viewport.addEventListener("pointermove", (event) => this.on_pointer_move(event));
		viewport.addEventListener("pointerup", (event) => this.on_pointer_up(event));
		viewport.addEventListener("pointercancel", (event) =>
			this.pointers.delete(event.pointerId)
		);
		viewport.addEventListener("dragstart", (event) => event.preventDefault());
	}

	on_pointer_down(event) {
		if (event.pointerType === "mouse" && (event.button !== 0 || this.on_scrollbar(event)))
			return;
		this.viewport.focus({ preventScroll: true });
		this.viewport.setPointerCapture(event.pointerId);
		this.pointers.set(event.pointerId, { clientX: event.clientX, clientY: event.clientY });
		this.moved = 0;
		this.dragging = this.pointers.size > 1;
		if (this.pointers.size === 2) this.pinch = this.get_pinch();
	}

	on_pointer_move(event) {
		const last = this.pointers.get(event.pointerId);
		if (!last) return;
		const dx = event.clientX - last.clientX;
		const dy = event.clientY - last.clientY;
		this.pointers.set(event.pointerId, { clientX: event.clientX, clientY: event.clientY });

		if (this.pointers.size === 2 && this.pinch && this.can_zoom()) {
			const now = this.get_pinch();
			this.zoom_to((this.scale * now.distance) / this.pinch.distance, now.x, now.y);
			this.pinch = now;
			return;
		}
		this.moved += Math.abs(dx) + Math.abs(dy);
		if (this.dragging || this.moved > 4) {
			this.dragging = true;
			this.viewport.classList.add("dragging");
			this.viewport.scrollLeft -= dx;
			this.viewport.scrollTop -= dy;
		}
	}

	on_pointer_up(event) {
		if (!this.pointers.delete(event.pointerId)) return;
		if (this.pointers.size) return;
		this.pinch = null;
		this.viewport.classList.remove("dragging");
		if (this.dragging) {
			this.last_press = null;
			return;
		}

		const now = { time: Date.now(), x: event.clientX, y: event.clientY };
		const last = this.last_press;
		const again =
			last &&
			now.time - last.time < DOUBLE_TAP_MS &&
			Math.hypot(now.x - last.x, now.y - last.y) < DOUBLE_TAP_PX;
		this.last_press = again ? null : now;
		// a mouse zooms on each click, but the second click of a double-click is not a new one
		if (event.pointerType !== "touch") {
			if (!again) this.toggle_at(event);
		} else if (again) {
			this.toggle_at(event);
		}
	}

	get_pinch() {
		const [a, b] = [...this.pointers.values()];
		const middle = this.point({
			clientX: (a.clientX + b.clientX) / 2,
			clientY: (a.clientY + b.clientY) / 2,
		});
		return {
			distance: Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY) || 1,
			...middle,
		};
	}
}
