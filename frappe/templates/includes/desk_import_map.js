for (const [file, source] of Object.entries(sources)) {
	if (source === null) continue;
	const blob = new Blob([source, "\n//# sourceURL=" + file], { type: "text/javascript" });
	imports[file] = URL.createObjectURL(blob);
}
for (const [key, path] of Object.entries(imports)) {
	if (!path.startsWith("/assets/frappe/js/")) continue;
	const file = path.split("?")[0];
	if (Object.hasOwn(sources, file)) imports[key] = imports[file];
}
const map = document.createElement("script");
map.type = "importmap";
map.textContent = JSON.stringify({ imports });
document.head.append(map);
