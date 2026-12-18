# Running Desk with browser modules

Desk loads plain JavaScript directly by default. No environment variable is required.
Install the locked dependencies and run the normal build. Only the plain
JavaScript entries in `frappe/desk/source_modules.json` skip esbuild. Vue
components, page islands, CSS, Studio and Flow keep their normal builds. Deploy the static files with their matching
Python code and restart all workers after changing JavaScript. To revert,
set `FRAPPE_DESK_SOURCE_MODULES=0` for both the build and the web workers,
rebuild and restart. To switch back, unset it in both places, rebuild and restart.

## Caching

Desk uses a content version in the startup URL and in URLs for individual
JavaScript files. Keep the query string in the cache key. Revalidating every
file on every page load can slow down repeat visits, especially over HTTP/1.1.

For example, in nginx's http block, define a policy for public static files.

```nginx
map $uri $frappe_default_cache {
    default "no-cache";
    "~[.]bundle[.][A-Z0-9]{8}[.](css|js)$" "public, max-age=31536000, immutable";
}
map $arg_v $frappe_static_cache {
    default $frappe_default_cache;
    "~^[a-f0-9]{16}$" "public, max-age=86400";
}
```

Use `add_header Cache-Control $frappe_static_cache;` in the existing public
static asset location only. Replace any conflicting cache directives and
preserve existing security headers. Never apply this policy to Desk HTML,
private files or API routes. The application handles the startup response.
Check that an unchanged module comes from browser cache on a second visit
and that editing it and restarting the workers gives it a new URL.
