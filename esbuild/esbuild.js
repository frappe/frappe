const path = require("path");
const direct_assets = new Set();
const direct_keys = new Set();
if (process.env.FRAPPE_DESK_SOURCE_MODULES === "1") {
	for (const file of require("../frappe/desk/source_modules.json")) {
		direct_assets.add(path.resolve(__dirname, "../frappe/public/js", file));
		direct_keys.add(path.basename(file));
	}
}
if (
	process.env.FRAPPE_DESK_SOURCE_MODULES === "1" &&
	process.env.FRAPPE_DESK_SOURCE_STYLES !== "0"
) {
	for (const key of Object.keys(require("../frappe/desk/source_styles.json"))) {
		direct_keys.add(key);
		direct_keys.add(`rtl_${key}`);
		direct_assets.add(
			path.resolve(__dirname, "../frappe/public/scss", key.replace(/\.css$/, ".scss"))
		);
	}
}
const fs = require("fs");
const os = require("os");
const { spawn, execFileSync } = require("child_process");
const crypto = require("crypto");
const glob = require("fast-glob");
const { update_assets_json, merge_island_assets } = require("./assets_json");
const { get_cached_island_assets } = require("./cached_islands");
const { build_page_islands, retire_legacy_page_islands } = require("./page_islands");
const esbuild = require("esbuild");
const yargs = require("yargs");
const cliui = require("cliui")();
const chalk = require("chalk");
const style_plugin = require("./style-plugin");
const { derive_rtl_styles } = require("./derive-rtl");
const ignore_assets = require("./ignore-assets");
const build_cleanup_plugin = require("./build-cleanup").plugin;

const {
	app_list,
	assets_path,
	apps_path,
	sites_path,
	get_public_path,
	log,
	log_warn,
	log_error,
	bench_path,
	get_redis_subscriber,
} = require("./utils");

const argv = yargs
	.usage("Usage: node esbuild [options]")
	.option("apps", {
		type: "string",
		description: "Run build for specific apps",
	})
	.option("files", {
		type: "string",
		description: "Run build for specified bundles",
	})
	.option("watch", {
		type: "boolean",
		description: "Run in watch mode and rebuild on file changes",
	})
	.option("live-reload", {
		type: "boolean",
		description: `Automatically reload Desk when assets are rebuilt.
			Can only be used with the --watch flag.`,
	})
	.option("production", {
		type: "boolean",
		description: "Run build in production mode",
	})
	.option("run-build-command", {
		type: "boolean",
		description: "Run build command for apps",
	})
	.option("save-metafiles", {
		type: "boolean",
		description:
			"Saves esbuild metafiles for built assets. Useful for analyzing bundle size. More info: https://esbuild.github.io/api/#metafile",
	})
	.option("using-cached", {
		type: "boolean",
		description:
			"Skips build and uses cached build artifacts to update assets.json (used by Bench)",
	})
	.option("esbuild-target", {
		type: "string",
		description: "Specifies the target of the build output.",
	})
	.option("force", {
		type: "boolean",
		description: "Run every app's build command, even when its sources did not change",
	})
	.option("verbose", {
		type: "boolean",
		description: "Print detailed build output",
	})
	.example("node esbuild --apps frappe,erpnext", "Run build only for frappe and erpnext")
	.example(
		"node esbuild --files frappe/website.bundle.js,frappe/desk.bundle.js",
		"Run build only for specified bundles"
	)
	.version(false).argv;

const APPS = !argv.apps ? app_list : argv.apps.split(",");
const FILES_TO_BUILD = argv.files ? argv.files.split(",") : [];
const WATCH_MODE = Boolean(argv.watch);
const PRODUCTION = Boolean(argv.production);
const RUN_BUILD_COMMAND = !WATCH_MODE && Boolean(argv["run-build-command"]);
const ESBUILD_TARGET = argv["esbuild-target"] || "es2020";
// Allow VERBOSE to be inherited by nested esbuild invocations (per-app
// build) via the environment; CLI flag propagation through yarn run breaks
// chained scripts like `yarn copy && cp`.
const VERBOSE = Boolean(argv.verbose) || process.env.FRAPPE_BUILD_VERBOSE === "1";

const TOTAL_BUILD_TIME = `${chalk.black.bgGreen(" DONE ")} Total Build Time`;
const NODE_PATHS = [].concat(
	// node_modules of apps directly importable
	app_list.map((app) => path.resolve(apps_path, app, "node_modules")).filter(fs.existsSync),
	// import js file of any app if you provide the full path
	app_list.map((app) => path.resolve(apps_path, app)).filter(fs.existsSync)
);
const USING_CACHED = Boolean(argv["using-cached"]);
const FORCE = Boolean(argv.force);
// In non-verbose mode we only keep the tail of child-process output so failed
// builds still have actionable context without growing unbounded. Verbose mode
// uses Infinity to preserve the full log for serialized flushing.
const MAX_OUTPUT_BUFFER = 20000;

execute().catch((e) => {
	if (!e?.reported) {
		console.error(e);
	}
	process.exit(1);
});

if (WATCH_MODE) {
	// listen for open files in editor event
	open_in_editor();
}

async function execute() {
	console.time(TOTAL_BUILD_TIME);
	if (USING_CACHED) {
		await update_assets_json_from_built_assets(APPS);
		await update_assets_json_in_cache();
		console.timeEnd(TOTAL_BUILD_TIME);
		process.exit(0);
	}

	let results;
	try {
		results = await build_assets_for_apps(APPS, FILES_TO_BUILD);
	} catch (e) {
		log_error("There were some problems during build");
		log();
		log(chalk.dim(e.stack));
		if (process.env.CI || PRODUCTION) {
			process.kill(process.pid);
		}
		return;
	}

	if (!WATCH_MODE) {
		if (VERBOSE) {
			log_built_assets(results);
			console.timeEnd(TOTAL_BUILD_TIME);
			log();
		} else {
			console.timeEnd(TOTAL_BUILD_TIME);
		}
	} else {
		log("Watching for changes...");
	}
	for (const result of results) {
		await write_assets_json(result.metafile);
	}
	if (RUN_BUILD_COMMAND) {
		results = null;
		await esbuild.stop();
		await run_build_command_for_apps(APPS);
		await run_page_island_build(APPS);
		if (APPS.includes("frappe")) {
			await run_frontend_build(
				"studio",
				path.resolve(__dirname, "..", "studio", "frontend")
			);
		}
	}
	if (!WATCH_MODE) {
		process.exit(0);
	}
}

// Switching to source mode leaves old hashes on disk. Keep them available for
// open tabs, but stop advertising Frappe's obsolete bundles to new pages.
function without_direct_assets(assets) {
	if (!direct_keys.size || !APPS.includes("frappe") || FILES_TO_BUILD.length) return assets;
	const next = { ...assets };
	for (const key of direct_keys) {
		if (next[key]?.startsWith("/assets/frappe/dist/")) delete next[key];
	}
	return next;
}

async function update_assets_json_from_built_assets(apps) {
	await retire_legacy_page_islands(bench_path);
	const assets = await get_assets_json_path_and_obj(false);
	const assets_rtl = await get_assets_json_path_and_obj(true);

	for (const app of apps) {
		assets.obj = await update_assets_obj(app, assets.obj, assets_rtl.obj);
	}

	for (const { obj, path } of [assets, assets_rtl]) {
		const data = JSON.stringify(without_direct_assets(obj), null, 4);
		await fs.promises.writeFile(path, data);
	}
}

async function update_assets_obj(app, assets, assets_rtl) {
	const app_path = path.join(apps_path, app, app);
	const dist_path = path.join(app_path, "public", "dist");
	const files = await glob("**/*.bundle.*.{js,css}", { cwd: dist_path });
	const assets_dist = path.join("assets", app, "dist");
	const prefix = path.join("/", assets_dist);

	// eg: "js/marketplace.bundle.6SCSPSGQ.js"
	for (const file of files) {
		const parts = path.basename(file).split(".");
		const key = [...parts.slice(0, -2), parts.at(-1)].join(".");
		if (app === "frappe" && direct_keys.has(key)) continue;

		const source_path = path.join(dist_path, file);
		const dest_path = path.join(sites_path, assets_dist, file);

		// Copy asset file from app/public to sites/assets
		if (!fs.existsSync(dest_path)) {
			const dest_dir = path.dirname(dest_path);
			fs.mkdirSync(dest_dir, { recursive: true });
			fs.copyFileSync(source_path, dest_path);
		}

		// eg: "js/marketplace.bundle.6SCSPSGQ.js"
		const value = path.join(prefix, file);
		if (file.includes("-rtl")) {
			assets_rtl[`rtl_${key}`] = value;
		} else {
			assets[key] = value;
		}
	}

	const islands = await get_cached_island_assets(dist_path, prefix);
	for (const [dir, written] of Object.entries(islands)) {
		assets = merge_island_assets(assets, path.posix.join(prefix, dir, "/"), written);
	}
	return assets;
}

function build_assets_for_apps(apps, files) {
	let { include_patterns, ignore_patterns } = files.length
		? get_files_to_build(files)
		: get_all_files_to_build(apps);

	return glob(include_patterns, { ignore: ignore_patterns }).then((files) => {
		let output_path = assets_path;

		let file_map = {};
		let style_file_map = {};
		for (let file of files) {
			if (direct_assets.has(path.resolve(file))) continue;
			let relative_app_path = path.relative(apps_path, file);
			let app = relative_app_path.split(path.sep)[0];

			let extension = path.extname(file);
			let output_name = path.basename(file, extension);
			if ([".css", ".scss", ".less", ".sass", ".styl"].includes(extension)) {
				output_name = path.join("css", output_name);
			} else if ([".js", ".ts"].includes(extension)) {
				output_name = path.join("js", output_name);
			}
			output_name = path.join(app, "dist", output_name);

			if (
				Object.keys(file_map).includes(output_name) ||
				Object.keys(style_file_map).includes(output_name)
			) {
				log_warn(`Duplicate output file ${output_name} generated from ${file}`);
			}
			if ([".css", ".scss", ".less", ".sass", ".styl"].includes(extension)) {
				style_file_map[output_name] = file;
			} else {
				file_map[output_name] = file;
			}
		}
		const build = Object.keys(file_map).length
			? build_files({ files: file_map, outdir: output_path })
			: null;
		// RTL stylesheets are derived from the compiled LTR CSS instead of
		// compiling every .bundle.scss a second time. Watch-mode rebuilds derive
		// again in watch_plugin's onEnd.
		let style_build = build_style_files({
			files: style_file_map,
			outdir: output_path,
		}).then(async (result) => {
			let rtl_result = await derive_rtl_styles(result.metafile);
			return rtl_result ? [result, rtl_result] : [result];
		});
		return Promise.all([build, style_build]).then(([build_result, style_results]) => [
			...(build_result ? [build_result] : []),
			...style_results,
		]);
	});
}

function get_all_files_to_build(apps) {
	let include_patterns = [];
	let ignore_patterns = [];

	for (let app of apps) {
		let public_path = get_public_path(app);
		include_patterns.push(
			path.resolve(public_path, "**", "*.bundle.{js,ts,css,sass,scss,less,styl,jsx}")
		);
		ignore_patterns.push(
			path.resolve(public_path, "node_modules"),
			path.resolve(public_path, "dist")
		);
	}

	return {
		include_patterns,
		ignore_patterns,
	};
}

function get_files_to_build(files) {
	// files: ['frappe/website.bundle.js', 'erpnext/main.bundle.js']
	let include_patterns = [];
	let ignore_patterns = [];

	for (let file of files) {
		let [app, bundle] = file.split("/");
		let public_path = get_public_path(app);
		include_patterns.push(path.resolve(public_path, "**", bundle));
		ignore_patterns.push(
			path.resolve(public_path, "node_modules"),
			path.resolve(public_path, "dist")
		);
	}

	return {
		include_patterns,
		ignore_patterns,
	};
}

function build_files({ files, outdir }) {
	// vue_style before cleanup: it re-hashes bundle filenames after inlining
	// css, and cleanup must judge staleness against the renamed metafile
	let build_plugins = [
		require("esbuild-plugin-vue3")(),
		require("./frappe-html"),
		require("./frappe-vue-style"),
		require("./sortable-global"),
		build_cleanup_plugin,
	];
	if (WATCH_MODE) build_plugins.push(watch_plugin);
	return build_or_watch(get_build_options(files, outdir, build_plugins));
}

function build_style_files({ files, outdir }) {
	let build_plugins = [ignore_assets, build_cleanup_plugin, style_plugin];

	if (WATCH_MODE) build_plugins.push(watch_plugin);
	let options = get_build_options(files, outdir, build_plugins);
	// Keep /*!rtl:...*/ control comments (ignore/raw blocks) in place so
	// derive-rtl.js can honor them; esbuild strips regular comments and moves
	// legal comments to EOF by default.
	options.legalComments = "inline";
	return build_or_watch(options);
}

// As of esbuild 0.17 the `watch`/`incremental` build options and the
// `onRebuild` callback were removed in favour of the context API. In watch
// mode we create a context, run the initial build via rebuild() (so callers
// still get a result with a metafile), and then start watching. Rebuilds are
// handled by `watch_plugin` via the onEnd hook.
async function build_or_watch(options) {
	if (!WATCH_MODE) {
		return esbuild.build(options);
	}
	let context = await esbuild.context(options);
	let result = await context.rebuild();
	await context.watch();
	return result;
}

// The `@framework/ui` package, as an app's frontend imports it. It ships raw
// source and lives inside this repo, so desk code reaches it by the same
// specifier instead of counting `../` up out of a bundle directory.
const FRAMEWORK_UI_PATH = path.resolve(__dirname, "..", "ui");

function get_build_options(files, outdir, plugins) {
	return {
		entryPoints: files,
		entryNames: "[dir]/[name].[hash]",
		target: [ESBUILD_TARGET],
		outdir,
		sourcemap: true,
		bundle: true,
		metafile: true,
		minify: PRODUCTION,
		nodePaths: NODE_PATHS,
		alias: {
			"@framework/ui": FRAMEWORK_UI_PATH,
			vue: "vue/dist/vue.runtime.esm-bundler.js",
		},
		define: {
			"process.env.NODE_ENV": JSON.stringify(PRODUCTION ? "production" : "development"),
			__VUE_OPTIONS_API__: JSON.stringify(true),
			__VUE_PROD_DEVTOOLS__: JSON.stringify(false),
		},
		plugins: plugins,
	};
}

// Replaces the old `onRebuild` watch callback (removed in esbuild 0.17). The
// onEnd hook fires after every build, so the first invocation (the initial
// build, whose assets.json is written by execute()) is skipped; subsequent
// rebuilds update assets.json and notify the browser.
const watch_plugin = {
	name: "frappe-watch",
	setup(build) {
		let first_build = true;
		build.onEnd(async (result) => {
			if (first_build) {
				first_build = false;
				return;
			}

			if (result.errors.length) {
				log_error("There was an error during rebuilding changes.");
				log();
				let error = {
					errors: result.errors,
					stack: result.errors.map((e) => e.text).join("\n"),
				};
				log(chalk.dim(error.stack));
				notify_redis({ error });
			} else {
				let metafiles = [result.metafile];
				// Style rebuilds must re-derive the RTL variants before
				// assets-rtl.json is written (no-op for the JS build).
				let rtl_result = await derive_rtl_styles(result.metafile);
				if (rtl_result) {
					metafiles.push(rtl_result.metafile);
				}

				let changed_files;
				for (let metafile of metafiles) {
					let { new_assets_json, prev_assets_json } = await write_assets_json(metafile);
					if (prev_assets_json) {
						changed_files = changed_files || [];
						changed_files.push(
							...get_rebuilt_assets(prev_assets_json, new_assets_json)
						);
					}
				}

				if (changed_files) {
					let timestamp = new Date().toLocaleTimeString();
					let message = `${timestamp}: Compiled ${changed_files.length} files...`;
					log(chalk.yellow(message));
					for (let filepath of changed_files) {
						let filename = path.basename(filepath);
						log("    " + filename);
					}
					log();
				}
				notify_redis({ success: true, changed_files });
			}
		});
	},
};

function log_built_assets(results) {
	let outputs = {};
	for (const result of results) {
		outputs = Object.assign(outputs, result.metafile.outputs);
	}
	let column_widths = [60, 20];
	cliui.div(
		{
			text: chalk.cyan.bold("File"),
			width: column_widths[0],
		},
		{
			text: chalk.cyan.bold("Size"),
			width: column_widths[1],
		}
	);
	cliui.div("");

	let output_by_dist_path = {};
	for (let outfile in outputs) {
		if (outfile.endsWith(".map")) continue;
		let data = outputs[outfile];
		outfile = path.resolve(outfile);
		outfile = path.relative(assets_path, outfile);
		let filename = path.basename(outfile);
		let dist_path = outfile.replace(filename, "");
		output_by_dist_path[dist_path] = output_by_dist_path[dist_path] || [];
		output_by_dist_path[dist_path].push({
			name: filename,
			size: (data.bytes / 1000).toFixed(2) + " Kb",
		});
	}

	for (let dist_path in output_by_dist_path) {
		let files = output_by_dist_path[dist_path];
		cliui.div({
			text: dist_path,
			width: column_widths[0],
		});

		for (let i in files) {
			let file = files[i];
			let branch = "";
			if (i < files.length - 1) {
				branch = "├─ ";
			} else {
				branch = "└─ ";
			}
			let color = file.name.endsWith(".js") ? "green" : "blue";
			cliui.div(
				{
					text: branch + chalk[color]("" + file.name),
					width: column_widths[0],
				},
				{
					text: file.size,
					width: column_widths[1],
				}
			);
		}
		cliui.div("");
	}
	log(cliui.toString());
}

// previous build's assets(-rtl).json contents, keyed per file, for comparison
let assets_json_history = {};

async function write_assets_json(metafile) {
	let rtl = false;
	let out = {};
	for (let output in metafile.outputs) {
		let info = metafile.outputs[output];
		let asset_path = "/" + path.relative(sites_path, output);
		if (info.entryPoint) {
			let key = path.basename(info.entryPoint);
			// Style bundles are keyed by their compiled extension: the
			// desk.bundle.scss entry point is "desk.bundle.css" in assets.json.
			if (asset_path.endsWith(".css")) {
				key = key.replace(/\.(scss|sass|less|styl|css)$/, ".css");
			}
			if (key.endsWith(".css") && asset_path.includes("/css-rtl/")) {
				rtl = true;
				key = `rtl_${key}`;
			} else if (out[key]) {
				log_warn(
					`${key} is built from more than one entry point, only ${asset_path} is served ` +
						`instead of ${out[key]}. Bundle names must be unique across apps.`
				);
			}
			out[key] = asset_path;
		}
	}

	const assets_json_path = get_assets_json_path(rtl);
	const { next: new_assets_json } = await update_assets_json(
		assets_json_path,
		(assets_json) => ({
			...without_direct_assets(assets_json),
			...out,
		})
	);
	let prev_assets_json = assets_json_history[assets_json_path];
	assets_json_history[assets_json_path] = new_assets_json;

	await update_assets_json_in_cache();
	if (argv["save-metafiles"]) {
		// use current timestamp in readable formate as a suffix for filename
		let current_timestamp = new Date().getTime();
		const metafile_name = `meta-${current_timestamp}.json`;
		await fs.promises.writeFile(`${metafile_name}`, JSON.stringify(metafile));
		log(`Saved metafile as ${metafile_name}`);
	}
	return {
		new_assets_json,
		prev_assets_json,
	};
}

async function update_assets_json_in_cache() {
	// Redis won't be present during docker image build
	if (process.env.FRAPPE_DOCKER_BUILD) {
		return;
	}

	// update assets_json cache in redis, so that it can be read directly by python
	let client = get_redis_subscriber("redis_cache");
	// handle error event to avoid printing stack traces
	try {
		await client.connect();
		await client.del("assets_json");
		await client.quit();
	} catch (e) {
		log_warn("Cannot connect to redis_cache to update assets_json");
	}
}

function get_assets_json_path(is_rtl) {
	return path.resolve(assets_path, is_rtl ? "assets-rtl.json" : "assets.json");
}

async function get_assets_json_path_and_obj(is_rtl) {
	const assets_json_path = get_assets_json_path(is_rtl);
	let assets_json;
	try {
		assets_json = await fs.promises.readFile(assets_json_path, "utf-8");
	} catch (error) {
		assets_json = "{}";
	}
	assets_json = JSON.parse(assets_json);
	return { obj: assets_json, path: assets_json_path };
}

function get_build_concurrency(app_count) {
	const raw = process.env.FRAPPE_BUILD_CONCURRENCY?.trim();
	if (raw) {
		const env_limit = Number(raw);
		if (Number.isInteger(env_limit)) {
			if (env_limit === 0) {
				return Math.min(1, app_count);
			}
			if (env_limit > 0) {
				return Math.min(env_limit, app_count);
			}
		}
	}
	const cpu_limit = Math.max(1, Math.floor(os.cpus().length / 2));
	return Math.min(cpu_limit, app_count);
}

// Track running app-build children so failures or signals can terminate all of
// them together and avoid orphaned processes.
const BUILD_CHILDREN = new Set();

function register_build_signal_handlers() {
	const exit_after_cleanup = (exit_code) => {
		terminate_build_children().finally(() => process.exit(exit_code));
	};

	const on_sigint = () => exit_after_cleanup(130);
	const on_sigterm = () => exit_after_cleanup(143);

	process.once("SIGINT", on_sigint);
	process.once("SIGTERM", on_sigterm);

	return () => {
		process.removeListener("SIGINT", on_sigint);
		process.removeListener("SIGTERM", on_sigterm);
	};
}

async function run_build_command_for_apps(apps) {
	BUILD_CHILDREN.clear();
	const build_apps = [];
	for (let app of apps) {
		if (app === "frappe") continue;

		let root_app_path = path.resolve(apps_path, app);
		let package_json = path.resolve(root_app_path, "package.json");

		if (!fs.existsSync(package_json)) {
			continue;
		}

		let { scripts } = require(package_json);
		if (!scripts?.build) {
			continue;
		}

		build_apps.push({ app, root_app_path });
	}

	if (!build_apps.length) {
		return;
	}

	const concurrency = get_build_concurrency(build_apps.length);
	const execution_mode =
		concurrency === 1 ? "sequentially" : `in parallel (${concurrency} workers)`;
	log(`Running build commands for ${build_apps.length} app(s) ${execution_mode}...`);

	const tasks = build_apps.map(
		({ app, root_app_path }) =>
			() =>
				run_app_build(app, root_app_path)
	);

	const unregister_signal_handlers = register_build_signal_handlers();
	try {
		await run_with_concurrency(tasks, concurrency);
	} catch (error) {
		await terminate_build_children();
		const errors = error instanceof AggregateError ? error.errors : [error];
		for (const err of errors) {
			log_error(`${err.command} failed for ${err.app || "an app"}`);
			if (VERBOSE) {
				// Child output (if any) was already streamed by flush_verbose;
				// surface the raw error so spawn/ENOENT failures aren't silent.
				log(chalk.dim(err.stack || err.message || String(err)));
			} else if (err.output) {
				log(err.output.trim());
			}
		}
		if (!VERBOSE && errors.some((e) => !e.output)) {
			log_warn("Run again with --verbose for more details.");
		}
		// Prevent the top-level execute().catch from re-dumping the same error:
		// verbose builds already streamed the child output, and non-verbose builds
		// just printed a trimmed summary above.
		error.reported = true;
		throw error;
	} finally {
		unregister_signal_handlers();
	}

	log("Build commands finished.");
}

async function run_page_island_build(apps) {
	const started = Date.now();
	const unregister_signal_handlers = register_build_signal_handlers();
	try {
		const passed = await build_page_islands(apps, {
			production: PRODUCTION,
			run: (command, cwd) =>
				run_command(command, { cwd, app: "page islands", step: "build" }),
			warn: (message, error) => {
				log_warn(message);
				if (error.output) log(error.output.trim());
			},
		});
		if (passed) {
			const elapsed = ((Date.now() - started) / 1000).toFixed(1);
			log(`${chalk.green("✔")} ${chalk.bold("page islands")} built in ${elapsed}s`);
		}
	} finally {
		unregister_signal_handlers();
	}
}

// The studio editor (studio/frontend/) is a vite app inside this repo, built like an app
// frontend; its output is part of frappe's assets, so a failure fails the build.
async function run_frontend_build(name, frontend_path) {
	const unregister_signal_handlers = register_build_signal_handlers();
	try {
		await run_app_build(name, frontend_path);
	} catch (error) {
		await terminate_build_children();
		log_error(`${error.command} failed for ${name}`);
		if (VERBOSE) {
			log(chalk.dim(error.stack || error.message || String(error)));
		} else if (error.output) {
			log(error.output.trim());
		} else {
			log_warn("Run again with --verbose for more details.");
		}
		error.reported = true;
		throw error;
	} finally {
		unregister_signal_handlers();
	}
}

async function run_app_build(app, root_app_path) {
	const started = Date.now();
	const stamp_path = path.join(root_app_path, "node_modules", ".frappe-build-inputs");
	const inputs = get_build_inputs(root_app_path);
	if (!FORCE && inputs && read_stamp(stamp_path) === inputs) {
		log(`${chalk.green("✔")} ${chalk.bold(app)} unchanged, build skipped`);
		return;
	}
	const commands = get_build_commands(root_app_path);
	fs.rmSync(stamp_path, { force: true });
	// every build, not only on a fresh checkout: an install made before an update lacks what the
	// new lockfile adds. The install returns in under a second when it is current
	await run_command(commands.install, { cwd: root_app_path, app, step: "install" });

	await run_command(commands.build, { cwd: root_app_path, app, step: "build" });
	if (inputs) fs.writeFileSync(stamp_path, inputs);

	if (!VERBOSE) {
		const elapsed = ((Date.now() - started) / 1000).toFixed(1);
		log(`${chalk.green("✔")} ${chalk.bold(app)} built in ${elapsed}s`);
	}
}

function get_build_inputs(root_app_path) {
	const hash = crypto.createHash("sha256");
	hash.update(`${process.version}\0${PRODUCTION}\0`);
	try {
		for (const dir of [root_app_path, FRAMEWORK_UI_PATH]) {
			const git = (...args) =>
				execFileSync("git", args, {
					cwd: dir,
					stdio: ["ignore", "pipe", "ignore"],
					maxBuffer: 256 * 1024 * 1024,
				}).toString();
			const top = git("rev-parse", "--show-toplevel").trim();
			hash.update(git("rev-parse", "HEAD:./"));

			const changed = git("status", "--porcelain", "-z", "--untracked-files=all", "--", ".");
			const entries = changed.split("\0");
			for (let i = 0; i < entries.length; i++) {
				const entry = entries[i];
				if (!entry) continue;
				hash.update(`${entry}\0`);
				const file = path.join(top, entry.slice(3));
				if (fs.statSync(file, { throwIfNoEntry: false })?.isFile()) {
					hash.update(fs.readFileSync(file));
				}
				if ("RC".includes(entry[0])) i++;
			}

			const ignored = git("-C", top, "status", "--porcelain", "-z", "--ignored")
				.split("\0")
				.filter((entry) => entry.startsWith("!! ") && !/__pycache__|\.pyc$/.test(entry));
			hash.update(ignored.join("\0"));
		}
	} catch {
		return null;
	}
	return hash.digest("hex");
}

function read_stamp(stamp_path) {
	try {
		return fs.readFileSync(stamp_path, "utf8");
	} catch {
		return null;
	}
}

// An app with pnpm-lock.yaml installs with pnpm; Yarn 1 cannot read that lockfile or install
// its workspace: dependencies. Every other app keeps Yarn.
function get_build_commands(root_app_path) {
	if (fs.existsSync(path.join(root_app_path, "pnpm-lock.yaml"))) {
		return {
			// the build has no terminal, so pnpm must not stop to ask before it recreates node_modules
			install: "pnpm install --frozen-lockfile --config.confirm-modules-purge=false",
			build: "pnpm build",
		};
	}
	return { install: "yarn install --frozen-lockfile", build: "yarn build" };
}

function run_command(command, { cwd, app, step }) {
	return new Promise((resolve, reject) => {
		const child = spawn(command, {
			cwd,
			shell: true,
			stdio: ["ignore", "pipe", "pipe"],
			env: VERBOSE ? { ...process.env, FRAPPE_BUILD_VERBOSE: "1" } : process.env,
		});

		BUILD_CHILDREN.add(child);

		const output_buffer = create_output_buffer({
			max_bytes: VERBOSE ? Infinity : MAX_OUTPUT_BUFFER,
		});
		const on_data = (chunk) => output_buffer.append(chunk);
		if (child.stdout) child.stdout.on("data", on_data);
		if (child.stderr) child.stderr.on("data", on_data);

		const flush_verbose = () => {
			if (!VERBOSE || !output_buffer.length) return;
			const banner = chalk.dim(`──── ${step} · ${chalk.bold(app)} ────`);
			const text = output_buffer.toString();
			const trailing = text.endsWith("\n") ? "" : "\n";
			process.stdout.write(`\n${banner}\n${text}${trailing}`);
		};

		child.on("error", (error) => {
			BUILD_CHILDREN.delete(child);
			flush_verbose();
			error.app = app;
			error.command = command;
			error.output = output_buffer.toString();
			reject(error);
		});

		child.on("close", (code, signal) => {
			BUILD_CHILDREN.delete(child);
			flush_verbose();
			if (code === 0) {
				resolve();
				return;
			}

			let exit_details = `exit code ${code}`;
			if (signal) {
				exit_details = `signal ${signal}`;
			} else if (code === null) {
				exit_details = "unknown exit status";
			}

			const error = new Error(`${step} command failed for ${app} (${exit_details})`);
			error.app = app;
			error.command = command;
			error.output = output_buffer.toString();
			reject(error);
		});
	});
}

function create_output_buffer({ max_bytes }) {
	const chunks = [];
	let size = 0;
	let truncated = false;

	const trim = () => {
		if (max_bytes === Infinity) return;
		while (size > max_bytes && chunks.length > 1) {
			size -= chunks.shift().length;
			truncated = true;
		}
		// A single remaining chunk can still exceed the cap; slice its tail.
		if (chunks.length === 1 && size > max_bytes) {
			const last = chunks[0];
			chunks[0] = last.subarray(last.length - max_bytes);
			size = chunks[0].length;
			truncated = true;
		}
	};

	return {
		append(chunk) {
			const buf = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
			chunks.push(buf);
			size += buf.length;
			trim();
		},
		toString() {
			if (!chunks.length) return "";
			const prefix = truncated ? "…(output truncated)…\n" : "";
			return prefix + Buffer.concat(chunks, size).toString();
		},
		get length() {
			return size;
		},
	};
}

function run_with_concurrency(tasks, concurrency) {
	let index = 0;
	let running = 0;
	const errors = [];

	return new Promise((resolve, reject) => {
		const maybe_done = () => {
			if (running !== 0) return;
			if (errors.length === 1) reject(errors[0]);
			else if (errors.length) reject(new AggregateError(errors, "One or more tasks failed"));
			else resolve();
		};

		const schedule = () => {
			if (errors.length) return;
			while (running < concurrency && index < tasks.length) {
				const task = tasks[index++];
				running += 1;
				Promise.resolve()
					.then(task)
					.then(() => {
						running -= 1;
						if (errors.length) maybe_done();
						else if (index === tasks.length && running === 0) resolve();
						else schedule();
					})
					.catch((error) => {
						running -= 1;
						errors.push(error);
						maybe_done();
					});
			}
		};

		if (!tasks.length) {
			resolve();
			return;
		}

		schedule();
	});
}

async function terminate_build_children({ grace_period_ms = 5000 } = {}) {
	const victims = Array.from(BUILD_CHILDREN);
	BUILD_CHILDREN.clear();

	if (!victims.length) return;

	for (const child of victims) {
		try {
			child.kill();
		} catch (error) {
			// no-op
		}
	}

	await wait_for_children_exit(victims, grace_period_ms);

	// Anything still alive after the grace period gets SIGKILL so we don't
	// leave orphaned package-manager/esbuild processes when the parent exits.
	for (const child of victims) {
		if (child.exitCode !== null || child.signalCode !== null) continue;
		try {
			child.kill("SIGKILL");
		} catch (error) {
			// no-op
		}
	}
}

function wait_for_children_exit(children, timeout_ms) {
	if (!children.length) return Promise.resolve();
	return new Promise((resolve) => {
		let remaining = children.length;
		let settled = false;
		const finish = () => {
			if (settled) return;
			settled = true;
			clearTimeout(timer);
			resolve();
		};
		const done = () => {
			remaining -= 1;
			if (remaining <= 0) finish();
		};
		const timer = setTimeout(finish, timeout_ms);
		timer.unref();
		for (const child of children) {
			if (child.exitCode !== null || child.signalCode !== null) {
				done();
			} else {
				child.once("close", done);
			}
		}
	});
}

async function notify_redis({ error, success, changed_files }) {
	// notify redis which in turns tells socketio to publish this to browser
	let payload = null;
	if (error) {
		let formatted = await esbuild.formatMessages(error.errors, {
			kind: "error",
			terminalWidth: 100,
		});
		let stack = error.stack.replace(new RegExp(bench_path, "g"), "");
		payload = {
			error,
			formatted,
			stack,
		};
	}
	if (success) {
		payload = {
			success: true,
			changed_files,
			live_reload: argv["live-reload"],
		};
	}

	let subscriber = get_redis_subscriber("redis_queue");
	try {
		await subscriber.connect();
		await subscriber.publish(
			"events",
			JSON.stringify({
				event: "build_event",
				message: payload,
			})
		);
		await subscriber.quit();
	} catch (e) {
		log_warn("Cannot connect to redis_queue for browser events");
	}
}

async function open_in_editor() {
	let subscriber = get_redis_subscriber("redis_queue");
	try {
		await subscriber.connect();
	} catch (e) {
		log_warn("Cannot connect to redis_queue for open_in_editor events");
	}
	subscriber.on("error", () =>
		log_warn("Cannot connect to redis_queue for open_in_editor events")
	);
	subscriber.subscribe("open_in_editor", (file) => {
		file = JSON.parse(file);
		let file_path = path.resolve(file.file);
		log("Opening file in editor:", file_path);
		let launch = require("launch-editor");
		launch(`${file_path}:${file.line}:${file.column}`);
	});
}

function get_rebuilt_assets(prev_assets, new_assets) {
	let added_files = [];
	let old_files = Object.values(prev_assets);
	let new_files = Object.values(new_assets);

	for (let filepath of new_files) {
		if (!old_files.includes(filepath)) {
			added_files.push(filepath);
		}
	}
	return added_files;
}
