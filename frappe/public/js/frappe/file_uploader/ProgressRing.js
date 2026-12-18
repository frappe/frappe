export default function makeProgressRing({ h }) {
	return {
		props: {
			primary: String,
			secondary: String,
			radius: Number,
			progress: Number,
			stroke: Number,
		},
		render() {
			const { primary, secondary, radius, progress, stroke } = this;
			const r = radius - 2 * stroke;
			const circumference = 2 * Math.PI * r;
			const circle = (color, offset) =>
				h("circle", {
					"stroke-dasharray": circumference + " " + circumference,
					style: { stroke: color, strokeDashoffset: offset },
					"stroke-width": stroke,
					fill: "transparent",
					r,
					cx: radius,
					cy: radius,
				});
			return h("svg", { class: "progress-ring", height: radius * 2, width: radius * 2 }, [
				circle(secondary, 0),
				circle(primary, circumference * (1 - progress / 100)),
				h(
					"text",
					{
						"dominant-baseline": "middle",
						"text-anchor": "middle",
						x: radius,
						y: radius,
					},
					progress + "%"
				),
			]);
		},
	};
}
