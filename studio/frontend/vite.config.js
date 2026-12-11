import fs from "fs"
import vue from "@vitejs/plugin-vue"
import frappeui from "frappe-ui/vite"
import path from "path"
import { defaultAllowedOrigins, defineConfig } from "vite"
import { getSiteNames, getViteDevServerPort } from "./vite/utils"
import sharedDependencyResolver from "./vite/sharedDependencyResolver"
import studioFolderWatcher from "./vite/studioFolderWatcher"
import studioRootAlias from "./vite/studioRootAlias"
import frameworkUIAlias from "./vite/frameworkUIAlias"
import lucideStaticAlias from "./vite/lucideStaticAlias"
import componentSlots from "./vite/componentSlots"
import frameworkui from "@framework/ui/vite"

const viteDevServerPort = getViteDevServerPort()
const siteNames = getSiteNames()
const isAllowedOrigin = (origin) =>
	defaultAllowedOrigins.test(origin) || (URL.canParse(origin) && siteNames.includes(new URL(origin).hostname))
const appsDir = path.resolve(__dirname, "../../../")
// Apps can be symlinked into apps/ from elsewhere (e.g. git worktrees under bench/.worktrees).
// For those, allow only the checkout's studio/ folder
const appSymlinkedSources = fs.readdirSync(appsDir).flatMap((entry) => {
	try {
		const realPath = fs.realpathSync(path.join(appsDir, entry))
		if (realPath.startsWith(appsDir + path.sep)) return []
		const studioDir = path.join(realPath, "studio")
		return fs.existsSync(studioDir) ? [studioDir] : []
	} catch {
		return []
	}
})
// Each exported studio app carries a tsconfig.json (for the @app/ alias). Ignore changes to these files to avoid unnecessary HMR reloads.
const isStudioAppTsconfig = (file) =>
	/^[^/]+\/studio\/[^/]+\/tsconfig\.json$/.test(path.relative(appsDir, file).replace(/\\/g, "/"))

// https://vitejs.dev/config/
export default defineConfig(({ command }) => {
	return {
		// the built editor is served from frappe's assets; the dev server stays at the root
		base: command === "build" ? "/assets/frappe/studio/" : "/",
		define: {
			__VUE_PROD_HYDRATION_MISMATCH_DETAILS__: false,
			__VUE_PROD_DEVTOOLS__: true,
		},
		server: {
			// site hostnames resolve to 127.0.0.1; vite's default `localhost` binds only ::1 on macOS
			host: "127.0.0.1",
			// explicitly set origin of generated assets (images, fonts, etc) during development.
			// Required for the app renderer running on webserver port
			// https://vite.dev/guide/backend-integration
			origin: `http://127.0.0.1:${viteDevServerPort}`,
			// the backend and the preview renderer address this port; failing beats drifting to another
			strictPort: true,
			// vite allows localhost, *.localhost and IP addresses by default
			allowedHosts: siteNames,
			// the renderer runs on the webserver port and loads its modules from this server
			cors: { origin: (origin, callback) => callback(null, isAllowedOrigin(origin)) },
			fs: {
				// Allow serving custom Vue components and page scripts from any app, including ones
				// symlinked from outside apps/
				allow: [appsDir, ...appSymlinkedSources],
			},
			watch: {
				// unplugin-vue-components generates this file which causes HMR while building other studio apps
				ignored: ["**/components.d.ts", "**/auto-imports.d.ts", isStudioAppTsconfig],
			},
		},
		plugins: [
			vue(),
			frappeui({
				frappeProxy: { source: "^/(desk|app|login|api|assets|files|private|flow)" },
				lucideIcons: true,
				buildConfig: false,
				jinjaBootData: false,
			}),
			frameworkui(),
			componentSlots(),
			studioRootAlias(),
			// Root must be the frontend dir
			sharedDependencyResolver(path.resolve(__dirname)),
			studioFolderWatcher(appsDir),
		],
		resolve: {
			alias: [
				...frameworkUIAlias(appsDir),
				lucideStaticAlias(__dirname),
				{ find: "@", replacement: path.resolve(__dirname, "src") },
			],
			// frappe-ui's code editor rejects extensions built from a second copy of these
			// (e.g. a language package resolved from a linked frappe-ui checkout).
			dedupe: [
				"@codemirror/state",
				"@codemirror/view",
				"@codemirror/language",
				"@lezer/common",
				"@lezer/highlight",
				"@lezer/lr",
			],
		},
		build: {
			rolldownOptions: {
				onwarn(warning, warn) {
					if (warning.code === "INVALID_ANNOTATION") return
					warn(warning)
				},
				input: {
					studio: path.resolve(__dirname, "index.html"),
					renderer: path.resolve(__dirname, "renderer.html"),
				},
			},
			outDir: "../../frappe/public/studio",
			emptyOutDir: true,
			// www/studio.html and the renderer template read the entry assets from here
			manifest: true,
			target: "es2015",
			// Sourcemaps add about 500 MB to the build's peak memory.
			sourcemap: false,
			reportCompressedSize: false,
			chunkSizeWarningLimit: 1000,
		},
		optimizeDeps: {
			// Pre-bundling splits frappe-ui in two: its .ts modules are bundled, its .vue files
			// are served raw, so a module-level singleton (the keyboard shortcut registry, the
			// imperative dialogs) gets one copy per side and each side only sees its own.
			// Every frappe-ui module is then served raw and carries a dep hash, so clear
			// node_modules/.vite when this config changes, or the stale ones 504.
			exclude: ["frappe-ui"],
			include: [
				"engine.io-client",
				"highlight.js/lib/core",
				"debug",
				// Pre-bundle all prosemirror packages. This makes sure that the editor loads only one copy.
				// Two copies cause the error "Duplicate use of selection JSON ID gapcursor".
				"prosemirror-changeset",
				"prosemirror-commands",
				"prosemirror-dropcursor",
				"prosemirror-gapcursor",
				"prosemirror-history",
				"prosemirror-inputrules",
				"prosemirror-keymap",
				"prosemirror-model",
				"prosemirror-schema-list",
				"prosemirror-state",
				"prosemirror-tables",
				"prosemirror-transform",
				"prosemirror-view",
			],
		},
	}
})
