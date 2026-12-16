# Tailwind scans the module list, not a glob

Tailwind writes no rule for a class it never scanned. Nothing throws. The component renders unstyled, in a way that reads like a design choice.

The mistake has one shape. Something describes what the bundle holds, and Tailwind scans that description, while something else assembles the bundle. A `content` list that names `.vue` files misses the `.ts` helper that holds the class literals. A list that names the app's own source misses frappe-ui, whose components apply classes on every island.

## Decision

The preset scans the modules the bundle is built from. It builds the bundle once, with a placeholder rule where the Tailwind sheet goes. At the end of that build the module list is known. The preset then compiles the Tailwind sheet from that list, in a small build of the directives alone, and puts the sheet where the placeholder was, ahead of the components' own styles. There is no `content` option for an app to keep.

The bundle's own CSS still goes through Tailwind, with a config that scans nothing, so `@apply` and `theme()` in a component's style resolve as before. The sheet goes through the same PostCSS plugins as the bundle's CSS, the app's own included, so a plugin such as one that turns width queries into container queries applies to the utilities too.

The list is the bundle, so it cannot drift from the bundle. It covers the app's source and every dependency compiled into it. The island's stylesheet is the only one inside its shadow root, so it has to carry a rule for every class the bundle applies.

The list leaves out an installed package that brings no `.vue` file into the bundle, such as Vue itself, reka-ui, `@vueuse/core` or dayjs. Such a package is compiled JS that applies no class of its own. On the page-island build these packages were three quarters of the 2.7 MB that Tailwind read, and the only rules they added were for words such as `sticky` and `capitalize` in their code. frappe-ui ships its components as `.vue`, so every frappe-ui module stays in the list, its `.ts` helpers included.

There is one build per app, not one per island ([0002](0002-an-app-builds-its-islands-together.md)).

## Rejected: a glob wide enough to be safe

A scan of all of an app's source took one island's stylesheet from 32 kB to 259 kB. The difference is the classes of every screen the island does not render.

## Rejected: scan the built JS for class names

It finds the same bugs and a pile of noise. A chunk carries its components' compiled CSS as a string. The escaped selectors in it read as class names, and those classes are already defined a line away.

## Under `watch`

Every rebuild compiles the sheet from the modules of that rebuild. A file imported after start-up is in the next scan, so no check against a scan list from start-up is needed.

## Rejected: a first build that only collects the module list

The preset did this first. It ran the whole build once with no stylesheet, kept the module list and discarded the output, then built again with the sheet. The first build compiled every Vue file a second time. On the page-island build of a bench with four pages it took 1.6 s of 6.0 s, and the second build spent 1.8 s more in Tailwind, most of it on packages that hold no classes. One build with the sheet compiled at its end takes about 4.1 s for the same output: the JS is byte for byte the same, and the stylesheet has the same rules in the same order, less the rules for those words.
