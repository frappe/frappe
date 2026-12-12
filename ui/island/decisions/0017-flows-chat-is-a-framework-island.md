# Flow's chat is a framework island

Flow's chat, `frappe.flow.chat`, was the only island with a build of its own: its own Vite config, toolchain install and frappe-ui version, rebuilt on every `bench build`. Built beside the chart, the two islands take 6.9 s wall and 12.7 s CPU instead of 12.0 s and 23.6 s, and an unchanged build takes 0.1 s instead of 6.9 s.

## Decision

The chat is an entry of framework's island build ([0015](0015-framework-builds-its-own-islands.md)), on `island-toolchain/`, like the chart. This amends 0015, whose build held only the islands desk draws by default.

Three choices follow from the shared build:

- **Rules that style the window are scoped to their island.** The islands share one stylesheet ([0004](0004-an-app-ships-one-island-stylesheet.md)), and Flow's CSS sets tokens on `:root` and styles `body` and `*`. Every rule from a file under `flow/` applies only under `:host([data-flow])`, which the chat's entry sets on its host (`ui/vite/island/scope-to-host.js`).
- **A breakpoint is the island's own width.** The chat sits in a panel beside the page, so a width media query becomes a container query, and every framework island's host is an inline-size container (`containerQueries` in the preset). The chart then lays out by its box too.
- **An entry keeps its code.** The launcher prefetches the chat's entry, so the build keeps each entry's modules in the entry (`preserveEntrySignatures: "allow-extension"`), the chart's too. Vue and frappe-ui sit in a chunk both share, which the prefetch does not fetch.

Both islands run under the preset's default budget.

## Rejected: Flow's build, reusing its output when unchanged

A smaller step with the same skip. It keeps a second toolchain install and a second frappe-ui version, and a page with both islands loads Vue and frappe-ui twice.

## Rejected: the island on a frappe-ui app's page

An app that already runs Vue and frappe-ui would load a second copy of each for the chat, and host its title and actions across the shadow root. It compiles the chat from source instead, as `@framework/ui/FlowChat`. The island stays for desk and for pages without frappe-ui.
