export function rank_options(options, query) {
	const q = query.toLowerCase();
	if (!q) return options;
	const rank = ({ label, value, badge }) => {
		const names = [label, value].map((name) => (name || "").toLowerCase());
		if (names.includes(q)) return 0;
		if (names.some((name) => name.startsWith(q))) return 1;
		if (names.some((name) => name.includes(q))) return 2;
		return (badge || "").toLowerCase().includes(q) ? 3 : -1;
	};
	return options.filter((o) => rank(o) >= 0).sort((a, b) => rank(a) - rank(b));
}
