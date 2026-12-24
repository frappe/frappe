#!/bin/bash
# Steps of the test jobs that use a Pilot bench. $DB is their database.
# Usage: server_tests.sh <bench|save-bench|wkhtmltopdf|site|assets|tests|web-tests|web|copy-site|services|playwright>
set -eo pipefail

DB="${DB:-mariadb}"

export PATH="$PILOT_HOME/bin:$PATH"
SITE_PYTHON="$BENCH/env/bin/python"

wait_for_database() {
	local ready
	case "$DB" in
		mariadb) ready="healthcheck.sh --connect --innodb_initialized" ;;
		# Over TCP, because the temporary server of the first start has only a socket.
		postgres) ready="pg_isready --quiet --host 127.0.0.1" ;;
		sqlite) return ;;
	esac
	timeout 120 bash -c "until docker exec $DB $ready &> /dev/null; do sleep 1; done" ||
		{ echo "$DB did not become ready within 120 seconds"; docker logs "$DB" || true; exit 1; }
}

wait_for_redis() {
	timeout 60 bash -c 'until redis-cli -u "$(jq -r .redis_cache "$BENCH/sites/common_site_config.json")" ping &> /dev/null; do sleep 0.2; done'
}

# Merge a JSON object into a config file.
update_json() {
	jq "${@:3}" ". + $2" "$1" > "$1.new"
	mv "$1.new" "$1"
}

# Print the newest artifact with this name. Merge queue runs cannot read the caches
# of this branch, so runs share files as artifacts. A fork can upload any name, so
# only the runs of this repository count.
download_artifact() {
	local id
	id=$(gh api "repos/$GITHUB_REPOSITORY/actions/artifacts?name=$1&per_page=100" --jq '
		[.artifacts[] | select((.expired | not) and .workflow_run.head_repository_id == .workflow_run.repository_id)][0].id // empty')
	[ -n "$id" ] && curl -fsSL --header "Authorization: Bearer $GH_TOKEN" \
		"$GITHUB_API_URL/repos/$GITHUB_REPOSITORY/actions/artifacts/$id/zip"
}

# Pilot installs only frappe's `dev` extra; the tests need these too.
install_test_packages() {
	# Sync, so that packages frappe dropped also leave a restored bench.
	local dev="$RUNNER_TEMP/bench-dev-dependencies.txt" all="$RUNNER_TEMP/requirements.txt"
	python -c 'import sys, tomllib; print(*(name + spec for name, spec in tomllib.load(open(sys.argv[1], "rb"))["tool"]["bench"]["dev-dependencies"].items()), sep="\n")' \
		"$BENCH/apps/frappe/pyproject.toml" > "$dev"
	(
		cd "$BENCH/apps/frappe"
		# The bench dev-dependencies win over the dev extra, as they do in a bench.
		{ echo "-e .[dev,test]" && cat "$dev"; } |
			uv pip compile --quiet --python "$SITE_PYTHON" --override "$dev" -o "$all" -
		uv pip sync --quiet --python "$SITE_PYTHON" "$all"
	)
}

init_bench() {
	# Pilot is stdlib-only: a checkout installs it.
	find "$PILOT_HOME" -mindepth 1 -delete
	git init --quiet "$PILOT_HOME"
	git -C "$PILOT_HOME" fetch --quiet --depth 1 https://github.com/frappe/pilot "$PILOT_SHA"
	git -C "$PILOT_HOME" checkout --quiet FETCH_HEAD

	# dpkg does not see the packages the apt cache restored.
	sudo apt-get install -y -qq --no-install-recommends build-essential pkg-config python3-dev libmariadb-dev

	# `pilot init` logs in to MariaDB. A SQLite bench needs no server and can hold
	# sites of any database, so the Postgres job makes one too.
	local bench_db=sqlite
	if [ "$DB" == "mariadb" ]; then
		bench_db=mariadb
		wait_for_database
	fi

	# Pilot clones a branch; the checkout is detached.
	git -C "$GITHUB_WORKSPACE" checkout --quiet -B ci-head

	mkdir -p "$BENCH"
	cat > "$PILOT_HOME/benches/common_config.toml" <<-EOF
		country = "India"

		[mariadb]
		host = "127.0.0.1"
		port = 3306
		admin_user = "root"
		root_password = "$DB_ROOT_PASSWORD"
		existing = true
	EOF
	cat > "$BENCH/bench.toml" <<-EOF
		[bench]
		name = "ci"
		db_type = "$bench_db"
		python = "3.14"
		watch_apps_js = false
		reload_python = false

		[[apps]]
		name = "frappe"
		repo = "$GITHUB_WORKSPACE"
		branch = "ci-head"

		[redis]
		cache_port = 13000
		queue_port = 11000
		redisearch = false

		[[workers]]
		queues = ["default", "short", "long"]
		count = 1
	EOF

	# A pull request has no published assets, so Pilot builds them.
	pilot -b ci init --skip-frontend
	git -C "$BENCH/apps/frappe" remote add upstream "https://github.com/$GITHUB_REPOSITORY"
	update_json "$BENCH/sites/common_site_config.json" \
		'{root_login: "root", root_password: $password, admin_password: "admin", server_script_enabled: 1}' \
		--arg password "$DB_ROOT_PASSWORD"
}

setup_bench() {
	echo "127.0.0.1 test_site" | sudo tee -a /etc/hosts
	git config --global init.defaultBranch main
	git config --global advice.detachedHead false
	printf '%s\n' FRAPPE_TEST_WEB_SERVER=0 FRAPPE_TEST_BACKGROUND_WORKER=0 >> "$GITHUB_ENV"

	# Signals do not reach a `pilot frappe` child, so `bench` skips Pilot.
	mkdir -p "$RUNNER_TEMP/bin"
	printf '#!/bin/sh\ncd "%s/sites" && exec "%s" -P -m frappe.utils.bench_helper frappe "$@"\n' "$BENCH" "$SITE_PYTHON" > "$RUNNER_TEMP/bin/bench"
	chmod +x "$RUNNER_TEMP/bin/bench"
	printf '%s\n' "$PILOT_HOME/bin" "$RUNNER_TEMP/bin" >> "$GITHUB_PATH"

	# The apt cache can come back empty; install the packages then.
	if ! command -v redis-server > /dev/null || ! command -v mariadb > /dev/null; then
		sudo apt-get install -y -qq --fix-missing libcups2-dev redis-server mariadb-client libmariadb-dev
	fi
	# The apt cache restores files without running ldconfig.
	sudo ldconfig

	# The restored bench is current, outdated (other packages) or missing.
	python="py$(python -c 'import platform; print(platform.python_version())')"
	packages="$python-$PACKAGES_HASH"
	restored=$(cat "$BENCH/.ci-packages" 2> /dev/null || true)
	if [ "$restored" == "$packages" ]; then
		state=current
	elif [ "${restored%%-*}" == "$python" ]; then
		state=outdated
	else
		state=missing
	fi
	echo "The restored bench is $state"

	echo "state=$state" >> "$GITHUB_OUTPUT"

	if [ "$state" != "missing" ]; then
		# Move the restored bench to this commit.
		git -C "$BENCH/apps/frappe" fetch --quiet --depth 1 "$GITHUB_WORKSPACE" HEAD
		git -C "$BENCH/apps/frappe" checkout --quiet --force FETCH_HEAD
	fi
	case "$state" in
		current) return ;;
		outdated)
			# Other packages: install what changed.
			pilot -b ci setup requirements
			yarn --cwd "$BENCH/apps/frappe/studio/frontend" install --frozen-lockfile
			(cd "$BENCH/apps/frappe" && node ui/vite/island/install-toolchain.js)
			;;
		missing) init_bench ;;
	esac
	install_test_packages
	pilot -b ci frappe setup-chrome
	echo "$packages" > "$BENCH/.ci-packages"
}

save_bench() {
	tar -C "$PILOT_HOME" --use-compress-program="zstd -T0" -cf "$RUNNER_TEMP/pilot-bench-$PILOT_SHA.tar.zst" .
}

# Only the program: its libraries and fonts are on the runner already.
install_wkhtmltopdf() {
	curl -fsSL --retry 3 --retry-all-errors -o "$RUNNER_TEMP/wkhtmltox.deb" \
		https://github.com/wkhtmltopdf/packaging/releases/download/0.12.6.1-2/wkhtmltox_0.12.6.1-2.jammy_amd64.deb
	dpkg-deb -x "$RUNNER_TEMP/wkhtmltox.deb" "$RUNNER_TEMP/wkhtmltox"
	sudo install "$RUNNER_TEMP/wkhtmltox/usr/local/bin/wkhtmltopdf" /usr/local/bin/
	wkhtmltopdf --version
}

create_site() {
	cd "$BENCH"

	# Only Redis is needed here, so `pilot start` is not used.
	for service in cache queue; do
		redis-server "config/redis_$service.conf" &> "$GITHUB_WORKSPACE/redis_$service.log" &
	done
	# The container may still be pulling, and it must accept logins.
	wait_for_database
	if [ "$DB" == "postgres" ]; then
		# The cached bench has the MariaDB login.
		update_json sites/common_site_config.json '{root_login: "postgres"}'
	fi

	site_args=(test_site --db-type "$DB" --db-host 127.0.0.1 --db-name test_frappe --db-password test_frappe --verbose)
	snapshot="$RUNNER_TEMP/site-snapshot/test_frappe.sql.gz"

	# migrate needs redis.
	if [ -f "$snapshot" ] && pilot -b ci frappe new-site "${site_args[@]}" --source-sql "$snapshot" \
		&& wait_for_redis && pilot -b ci frappe --site test_site migrate; then
		echo "Restored the site from a snapshot"
	else
		if [ -f "$snapshot" ]; then
			echo "::warning::The site snapshot did not restore, so a fresh site is installed"
		fi
		pilot -b ci frappe new-site "${site_args[@]}" --force
		if [ "$SAVE_SNAPSHOT" == "true" ]; then
			mkdir -p "$RUNNER_TEMP/new-site-snapshot"
			docker exec mariadb mariadb-dump --user=root --password="$DB_ROOT_PASSWORD" test_frappe |
				gzip > "$RUNNER_TEMP/new-site-snapshot/test_frappe.sql.gz"
		fi
	fi

	update_json sites/test_site/site_config.json '{
		allow_tests: 1,
		host_name: "http://test_site:8000",
		auto_email_id: "test@example.com",
		mail_server: "localhost",
		mail_port: 2525,
		mail_login: "test@example.com",
		mail_password: "test",
		disable_mail_smtp_authentication: 1,
		monitor: 1
	}'
	if [ "$DB" == "mariadb" ]; then
		update_json sites/test_site/site_config.json '{use_mysqlclient: 1}'
	fi
	wait_for_redis
}

prepare_assets() {
	# Named after every tracked file the asset build reads.
	local hash archive path
	local paths=(apps/frappe/frappe/public/{dist,studio,flow,app_builds} sites/assets/{assets.json,assets-rtl.json,locale})
	hash=$({
		git ls-files -s -- . ':!*.py' ':!*.md' ':!.github'
		git ls-files -s -- frappe/bundler.py frappe/hooks.py frappe/commands/utils.py frappe/gettext frappe/studio
	} | sha256sum | cut -d' ' -f1)
	archive="built-assets-$hash.tar.gz"

	cd "$BENCH"
	# A bench that was just made has built its assets. A restored one has those of
	# another commit.
	if [ "$BENCH_STATE" != "missing" ]; then
		if download_artifact "$archive" > "$RUNNER_TEMP/$archive"; then
			echo "Restored the built assets"
			rm -rf "${paths[@]}"
			tar -xzf "$RUNNER_TEMP/$archive"
			(cd sites && "$SITE_PYTHON" -c "import frappe; frappe.init(''); from frappe.bundler import make_asset_dirs, setup; setup(); make_asset_dirs()")
			return
		fi
		CI=Yes pilot -b ci build --force
	fi

	if [ "$SAVE_ASSETS" == "true" ]; then
		mkdir -p "$RUNNER_TEMP/new-built-assets"
		for path in "${paths[@]}"; do
			if [ -e "$path" ]; then echo "$path"; fi
		done | tar -czf "$RUNNER_TEMP/new-built-assets/$archive" --files-from=-
	fi
}

start_web_server() {
	env -u FRAPPE_SENTRY_DSN pilot -b ci frappe serve --port 8000 &> "$GITHUB_WORKSPACE/bench_web.log" &
	if ! curl --fail --silent --show-error --retry 30 --retry-delay 1 --retry-connrefused \
		http://test_site:8000/api/method/ping > /dev/null; then
		echo "Frappe web server did not become ready"
		cat "$GITHUB_WORKSPACE/bench_web.log"
		exit 1
	fi
}

start_worker() {
	env -u FRAPPE_SENTRY_DSN pilot -b ci frappe worker &> "$GITHUB_WORKSPACE/bench_worker.log" &
	if ! site_python "import time; from frappe.utils.background_jobs import get_workers; assert any(get_workers() or time.sleep(0.5) for _ in range(60))"; then
		echo "Frappe background worker did not become ready"
		cat "$GITHUB_WORKSPACE/bench_worker.log"
		exit 1
	fi
}

# A second site for the UI tests, copied like the parallel server tests copy theirs.
copy_site() {
	docker exec mariadb bash -eo pipefail -c '
		export MYSQL_PWD="$MARIADB_ROOT_PASSWORD"
		mariadb --user=root --execute="
			CREATE DATABASE test_frappe_2;
			CREATE USER test_frappe_2 IDENTIFIED BY \"test_frappe\";
			GRANT ALL PRIVILEGES ON test_frappe_2.* TO test_frappe_2"
		mariadb-dump --user=root --single-transaction test_frappe | mariadb --user=root test_frappe_2'
	cp -a sites/test_site sites/test_site_2
	update_json sites/test_site_2/site_config.json \
		'{db_name: "test_frappe_2", db_user: "test_frappe_2", host_name: "http://test_site_2:8000"}'
}

# What the UI tests need: the web server, socketio and a worker.
start_services() {
	# As `bench start` does: the browser then finds socketio on its own port.
	export DEV_SERVER=1
	start_web_server
	node apps/frappe/socketio.js &> "$GITHUB_WORKSPACE/bench_socketio.log" &
	start_worker
}

# run-ui-tests skips its own install when Playwright is there. That one runs
# `yarn add`, which downloads every package of frappe, as there is no yarn cache.
install_playwright() {
	local version
	version=$(sed -n 's/^PLAYWRIGHT_VERSION = "\(.*\)"$/\1/p' apps/frappe/frappe/commands/testing.py)
	mkdir -p "$RUNNER_TEMP/playwright"
	npm install --no-audit --no-fund --prefix "$RUNNER_TEMP/playwright" "@playwright/test@${version:?}"
	cp -a "$RUNNER_TEMP/playwright/node_modules/." apps/frappe/node_modules/

	# The system packages of Chromium, mostly fonts, are cached with the browser.
	# apt downloads only the ones that are missing or outdated.
	local packages="$HOME/.cache/playwright-packages" archives=/var/cache/apt/archives
	mkdir -p "$packages"
	echo 'APT::Keep-Downloaded-Packages "true";' | sudo tee /etc/apt/apt.conf.d/99keep-packages > /dev/null
	sudo apt-get clean
	sudo find "$packages" -name '*.deb' -exec cp -t "$archives" {} +
	apps/frappe/node_modules/.bin/playwright install-deps chromium
	find "$archives" -maxdepth 1 -name '*.deb' -exec cp -t "$packages" {} +
}

# Run one phase of the tests: <phase> [run-tests arguments]
run_phase() {
	local coverage=()
	if [ "$CAPTURE_COVERAGE" == "true" ]; then
		coverage=(--coverage)
	fi
	pilot -b ci frappe --site test_site run-tests --app frappe --retries 1 "${coverage[@]}" \
		"${@:2}" "${module_args[@]}" || status=1
	if [ -f sites/coverage.xml ]; then
		mv sites/coverage.xml "sites/coverage-$1.xml"
	fi
}

site_python() {
	(cd sites && "$SITE_PYTHON" -c "import frappe; frappe.init('test_site'); $1")
}

run_web_tests() {
	start_web_server
	export FRAPPE_TEST_WEB_SERVER=1
	run_phase web-server --test-service web-server
}

run_tests() {
	cd "$BENCH"
	if [ -n "$SELECTED_TESTS" ]; then
		printf '%s' "$SELECTED_TESTS" | tr ' ' '\n' > "$RUNNER_TEMP/selected_tests.txt"
		module_args=(--module-list-path "$RUNNER_TEMP/selected_tests.txt")
	fi
	run_phase parallel --workers "$WORKERS" --shard "$SHARD/$SHARDS" \
		--timings-path "$RUNNER_TEMP/test-timings.json" \
		--write-timings "$BENCH/sites/test-timings-${SHARD}.json"

	# SQLite has a job of its own for the web server tests, and none for the worker tests.
	if [ "$SHARD" = "1" ] && [ "$DB" != "sqlite" ]; then
		run_web_tests
	fi

	if [ "$SHARD" = "$SHARDS" ] && [ "$DB" != "sqlite" ]; then
		site_python "from frappe.utils.background_jobs import get_redis_conn; get_redis_conn().flushdb()"
		start_worker
		export FRAPPE_TEST_BACKGROUND_WORKER=1
		run_phase background-worker --test-service background-worker
	fi
}

# What run_phase adds to.
status=0
module_args=()

case "$1" in
	bench) setup_bench ;;
	save-bench) save_bench ;;
	wkhtmltopdf) install_wkhtmltopdf ;;
	site) create_site ;;
	assets) prepare_assets ;;
	tests) run_tests ;;
	web-tests) cd "$BENCH" && run_web_tests ;;
	web) cd "$BENCH" && start_web_server ;;
	copy-site) cd "$BENCH" && copy_site ;;
	services) cd "$BENCH" && start_services ;;
	playwright) cd "$BENCH" && install_playwright ;;
	*) echo "Unknown step: $1"; exit 1 ;;
esac
exit "$status"
