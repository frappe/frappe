const DATA_KEY = "bs.carousel";
const DEFAULTS = { interval: 5000, pause: "hover", wrap: true };
const METHODS = ["next", "prev", "pause", "cycle", "dispose"];

class Carousel {
	constructor(element, config) {
		this.element = element;
		this.inner = element.querySelector(".carousel-inner");
		this.indicators = element.querySelector(".carousel-indicators");
		this.config = { ...DEFAULTS, ...config };
		this.timer = null;
		this.paused = false;
		this.listeners = new AbortController();

		const signal = this.listeners.signal;
		this.inner.addEventListener("scroll", () => this.sync(), { passive: true, signal });
		if (this.config.pause === "hover") {
			element.addEventListener("mouseenter", () => this.stop(), { signal });
			element.addEventListener("mouseleave", () => this.start(), { signal });
		}
		this.sync();
	}

	get items() {
		return [...this.inner.querySelectorAll(":scope > .carousel-item")];
	}

	get index() {
		return Math.round(Math.abs(this.inner.scrollLeft) / this.inner.clientWidth) || 0;
	}

	sync() {
		const index = this.index;
		this.items.forEach((item, i) => item.classList.toggle("active", i === index));
		[...(this.indicators?.children || [])].forEach((indicator, i) =>
			indicator.classList.toggle("active", i === index)
		);
	}

	to(index) {
		const items = this.items;
		if (!items[index]) return;
		this.inner.scrollTo({ left: items[index].offsetLeft - items[0].offsetLeft });
		if (this.timer) this.start();
	}

	next() {
		this.step(1);
	}

	prev() {
		this.step(-1);
	}

	step(delta) {
		const count = this.items.length;
		const index = this.index + delta;
		this.to(this.config.wrap ? (index + count) % count : index);
	}

	pause() {
		this.paused = true;
		this.stop();
	}

	cycle() {
		this.paused = false;
		this.start();
	}

	start() {
		this.stop();
		if (!this.config.interval || this.paused) return;
		this.timer = setInterval(() => {
			if (!document.hidden && this.element.offsetParent) this.next();
		}, this.config.interval);
	}

	stop() {
		clearInterval(this.timer);
		this.timer = null;
	}

	dispose() {
		this.stop();
		this.listeners.abort();
		$.removeData(this.element, DATA_KEY);
	}
}

$.fn.carousel = function (config) {
	return this.each(function () {
		let carousel = $(this).data(DATA_KEY);
		if (!carousel) {
			const options = typeof config === "object" ? config : {};
			carousel = new Carousel(this, { ...$(this).data(), ...options });
			$(this).data(DATA_KEY, carousel);
		}

		if (typeof config === "number") carousel.to(config);
		else if (METHODS.includes(config)) carousel[config]();
		else if (carousel.config.ride) carousel.cycle();
	});
};

$(document).on("click.bs.carousel", "[data-slide], [data-slide-to]", function (e) {
	const target = this.closest(".carousel");
	if (!target) return;
	e.preventDefault();
	const slide_to = this.getAttribute("data-slide-to");
	$(target).carousel(
		slide_to === null ? this.getAttribute("data-slide") : parseInt(slide_to, 10)
	);
});

$(window).on("load.bs.carousel", () => $('[data-ride="carousel"]').carousel());
