// node --test realtime/middlewares/authenticate.test.mjs

import assert from "node:assert/strict";
import Module from "node:module";
import { test } from "node:test";

function loadAuthenticateMiddleware() {
	const originalLoad = Module._load;
	Module._load = function (request, parent, isMain) {
		if (request === "cookie") {
			return {
				parse(str) {
					if (!str) return {};
					return Object.fromEntries(
						str.split(";").map((part) => {
							const idx = part.indexOf("=");
							return idx === -1
								? [part.trim(), ""]
								: [part.slice(0, idx).trim(), part.slice(idx + 1).trim()];
						})
					);
				},
			};
		}
		if (request === "../../node_utils" || request === "../node_utils") {
			return {
				get_conf: () => ({ socketio_port: 9000 }),
				get_redis_subscriber: () => ({
					isOpen: true,
					on: () => {},
					connect: async () => {},
					get: async () => null,
				}),
			};
		}
		return originalLoad.call(this, request, parent, isMain);
	};

	try {
		const require = Module.createRequire(import.meta.url);
		const resolved = require.resolve("./authenticate.js");
		delete require.cache[resolved];
		return require("./authenticate.js");
	} finally {
		Module._load = originalLoad;
	}
}

const authenticate = loadAuthenticateMiddleware();

test("returns immediately after Invalid namespace without calling fetch or next again", async () => {
	const originalFetch = globalThis.fetch;
	let fetchCalls = 0;
	globalThis.fetch = async () => {
		fetchCalls += 1;
		return { json: async () => ({ message: {} }) };
	};

	try {
		const calls = [];
		const socket = {
			nsp: { name: "/wrong.site" },
			request: {
				headers: {
					host: "right.site",
					origin: "http://right.site",
					cookie: "sid=abc",
				},
			},
		};

		authenticate(socket, (err) => calls.push(err));
		await new Promise((resolve) => setTimeout(resolve, 20));

		assert.equal(calls.length, 1);
		assert.equal(calls[0]?.message, "Invalid namespace");
		assert.equal(fetchCalls, 0);
	} finally {
		globalThis.fetch = originalFetch;
	}
});

test("returns Invalid origin when host and origin differ", () => {
	const calls = [];
	const socket = {
		nsp: { name: "/right.site" },
		request: {
			headers: {
				host: "right.site",
				origin: "http://other.site",
				"x-frappe-site-name": "right.site",
				cookie: "sid=abc",
			},
		},
	};

	authenticate(socket, (err) => calls.push(err));
	assert.equal(calls.length, 1);
	assert.equal(calls[0]?.message, "Invalid origin");
});
