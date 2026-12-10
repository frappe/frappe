# Each app builds its page islands

[0013](0013-framework-builds-page-islands.md) ran one page-island build for the whole bench, into framework's dist. Its output depended on which apps sat on the bench. No app's CI ever has that set, so no prebuilt archive could carry it, and every bench with a second app that has pages built them after install.

## Decision

The page build runs once per app, still on framework's `island-toolchain/`, and writes to `sites/assets/<app>/dist/island/pages/`. An app's pages are now a function of that app alone. The app's CI builds them with the rest of its assets, its archive carries them, and a bench that installs the archive builds nothing.

The app's asset build runs it: esbuild builds the pages of the apps it builds, after their own build commands, and warns when it fails. Every caller of that build, `bench build` and a CI job alike, gets the pages with no step of its own. It no longer runs from `after_app_build`. `bench build --app <app>` rebuilds only that app's pages, and each app keeps its own input stamp, so a change to one app's page leaves the others' builds alone.

The folder sits inside the app's islands folder. A build owns the files directly in its directory, `chunks/` and `assets/`, and the assets.json keys that point at those files. A subdirectory is another build's, so the two builds cannot empty or unregister each other.

The cost is one copy of Vue and frappe-ui per app that has pages, about 100 kB gzipped, where the bench-wide build shared one. Pages of one app still share it ([0002](0002-an-app-builds-its-islands-together.md)), and a reader seldom opens pages of two apps in one visit.

The first build removes `frappe/dist/page-island/` and its keys, which the bench-wide build left.

## Rejected: keep one build and share Vue through an import map

Each app compiles its pages with `vue` and `frappe-ui` left bare, and framework ships both at fixed URLs. That is the shared runtime [0001](0001-an-app-bundles-its-own-island.md) rejected, for the same reasons: a specifier the map misses is bundled silently, and frappe-ui's components are source each build's Tailwind compiles, so a shared copy leaves the app's sheet without their classes.

## Rejected: a sibling folder, `dist/page-island/` per app

It needs no change to ownership, since the two builds never share a directory. The folders read as two kinds of thing when they are one: page islands are islands.
