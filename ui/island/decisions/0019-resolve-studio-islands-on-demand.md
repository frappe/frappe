# Resolve Studio islands on demand

[0014](0014-assets-json-is-the-island-registry.md) made `assets.json` the registry for islands built by the bench. Studio can build an app when a user publishes it on a site. Two sites on the same bench can have different Studio apps with the same name.

## Decision

When `<Island>` requests a name, `frappe.utils.island.get_island_assets` checks the registry first. If the name is missing, it calls `frappe.studio.islands.get_island_assets` directly.

Studio handles names such as `frappe.studio.todos`. It checks that the app has Publish as Island enabled and at least one published page, then reads the island entry from the app's build manifest.

Desk boot reads only the registry. It skips Studio lookups, so `frappe.ui.mount_island` and Desk pickers cannot discover Studio islands.

## Alternatives

- Writing Studio islands to the bench-wide `assets.json` would mix sites and lose entries on rebuild.
- Listing every Studio island at boot would make Desk load data it does not use.
- A public resolver hook can wait until another app needs to resolve islands outside the registry.
