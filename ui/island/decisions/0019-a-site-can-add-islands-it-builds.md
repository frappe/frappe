# A site can add islands it builds

[0014](0014-assets-json-is-the-island-registry.md) made assets.json the registry. assets.json lists what `bench build` built. Some islands are built later, on the site, from records a user edits. A Studio app is one: its build lands in the site's files when someone publishes it, and assets.json never names it.

## Decision

An app resolves those islands with an `island_assets` hook. The hook is a method that takes an island's name and returns `{"js": url, "css": url or None}`, or `None` for a name it does not know.

```python
island_assets = ["someapp.islands.get_island_assets"]
```

`frappe.utils.island.get_island_assets` asks the registry first. If the registry does not have the name, it asks each hook until one answers. A hook can therefore not replace an island that a build registered. `<Island>` already resolves a name through this call, so it hosts these islands without a change.

The hook runs only when a host asks for an island by name. `get_ui_islands()` and boot do not call it, so the cost does not grow with the number of islands on the site, and desk boot does not pay it.

It follows that desk does not know these islands. `frappe.ui.mount_island` resolves against boot, and the pickers that read `frappe.boot.ui_islands`, such as the Vue Component field in Form Builder, do not list them. That is intended: a Studio app has its own routes and navigation, and desk links to it.

The installed-app filter does not apply to a hooked island. assets.json is bench-wide, so the filter keeps another site's islands out. A hook runs on this site only, so what it returns is already this site's.

## Rejected: the hook lists every island

The hook returns all its islands in assets.json's own shape, and boot carries them.

Every desk boot then finds and reads every site-built island, for a host that is not desk. It also puts them in desk's pickers.

## Rejected: the app writes its islands into assets.json

The builds would then need the bench's assets folder, and one site's island would appear on every site of the bench. It would also be lost the next time `bench build` writes the file.
