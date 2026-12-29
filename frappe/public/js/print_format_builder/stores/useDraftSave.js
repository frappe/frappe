import { computed, nextTick, onUnmounted, ref } from "vue";
import { zone_fields } from "../components/letterhead/zone_fields";
import { clone_plain } from "../utils";

const LETTERHEAD_EDITED_FIELDS = [
	...Object.values(zone_fields("header")),
	...Object.values(zone_fields("footer")),
	"custom_css",
];

const RETRY_DELAY = 15000;
const MAX_RETRY_DELAY = 60000;
const RETRY_STATUSES = [0, 429, 502, 503, 504, 508];

export function call_format(name, method, args = {}, opts = {}) {
	return frappe.call({
		method: "frappe.printing.doctype.print_format.print_format." + method,
		args: { name, ...args },
		...opts,
	});
}

export function useDraftSave({
	name,
	print_format,
	letterhead,
	layout,
	dirty,
	viewing_version,
	get_preview_format_doc,
	fetch,
	get_edited_doc,
	forget_version,
	after_replace,
}) {
	// count, not a flag — autosave and a manual save can overlap
	const saving_count = ref(0);
	const save_failed = ref(false);
	const failed_letterheads = ref([]);
	const letterhead_unsaved = computed(() => unsaved_letterheads().length > 0);
	const last_error = ref("");
	const has_draft = ref(false);
	const save_status = computed(() =>
		save_failed.value || failed_letterheads.value.length
			? "failed"
			: saving_count.value > 0
			? "saving"
			: has_draft.value
			? "draft"
			: "saved"
	);
	// bumped by every apply/discard so a reply from an autosave that was already in
	// flight can't put the draft back after it was cleared
	let draft_epoch = 0;
	// paused after a failure so the error dialog doesn't loop; the next edit,
	// a manual save, a flush or a retry re-arms it
	let autosave_stopped = false;
	// one autosave at a time — a second would carry the same `modified` as the one
	// still in flight and be rejected as stale. An apply/discard moves the timestamp
	// too, so a queued autosave waits for it rather than firing against the old one.
	let autosave_inflight = false;
	let autosave_promise = null;
	let applying = false;

	let conflict = null;
	let kept_modified = null;
	let unconfirmed_draft = null;
	let retry_timer = null;
	let retry_delay = RETRY_DELAY;

	const call = (method, args) =>
		call_format(name, method, args, {
			error_handlers: { TimestampMismatchError: resolve_conflict },
		});

	function resolve_conflict() {
		if (conflict) return;
		save_failed.value = true;
		autosave_stopped = true;
		dirty.value = true;
		conflict = adopt_own_draft()
			.then((adopted) => adopted || ask_which_to_keep())
			.catch(retry_if_possible)
			.finally(() => (conflict = null));
	}
	function adopt_own_draft() {
		if (!unconfirmed_draft) return Promise.resolve(false);
		return get_latest().then((latest) => {
			const draft = frappe.utils.parse_json(latest.draft_data);
			const comparable = (fields, key) =>
				key === "roles" ? (fields.roles || []).map((row) => row.role) : fields[key];
			const is_own =
				!!draft &&
				Object.keys(draft).every((key) =>
					frappe.utils.deep_equal(
						comparable(draft, key),
						comparable(unconfirmed_draft, key)
					)
				);
			unconfirmed_draft = null;
			if (!is_own) return false;
			print_format.value.modified = latest.modified;
			autosave_stopped = false;
			autosave_changes();
			return after_autosave().then(() => true);
		});
	}
	function get_latest() {
		return Promise.resolve(
			frappe.call("frappe.client.get", { doctype: "Print Format", name })
		).then((r) => r.message);
	}
	function ask_which_to_keep() {
		return new Promise((resolve) => {
			let chosen = false;
			const choose = (action) => () => {
				chosen = true;
				dialog.hide();
				action().catch(retry_if_possible).then(resolve);
			};
			const dialog = new frappe.ui.Dialog({
				title: __("This print format was changed elsewhere"),
				static: true,
				primary_action_label: __("Keep my changes"),
				primary_action: choose(keep_mine),
				secondary_action_label: __("Load the latest version"),
				secondary_action: choose(load_latest),
				on_hide: () => chosen || resolve(),
			});
			dialog.$body.append(
				`<p>${__(
					"{0} was saved in another tab or by another user while you were editing.",
					[frappe.utils.bold(name)]
				)}</p>
				<p>${__(
					"Keep my changes: your version becomes the draft. The other one is added to Version history, where you can restore it."
				)}</p>
				<p>${__(
					"Load the latest version: the other version opens here and your changes since the last save are removed."
				)}</p>`
			);
			dialog.show();
		});
	}
	function keep_mine() {
		frappe.dom.freeze(__("Saving…"));
		return get_latest()
			.then((latest) => {
				const { modified, modified_by, draft_data } = latest;
				const save_mine = () => call("save_draft", { data: get_edited_doc(), modified });
				if (kept_modified === modified) return save_mine();
				return call("save_version", {
					label:
						modified_by === frappe.session.user
							? __("Changes from another tab")
							: __("Changes by {0}", [frappe.user.full_name(modified_by)]),
					data: { ...latest, ...frappe.utils.parse_json(draft_data) },
					modified,
				}).then(() => {
					kept_modified = modified;
					return save_mine();
				});
			})
			.then((r) => {
				print_format.value.modified = r.message;
				has_draft.value = true;
				autosave_stopped = false;
				save_failed.value = false;
				last_error.value = "";
				after_replace();
				frappe.show_alert({
					message: __("Your changes are saved as the draft"),
					indicator: "green",
				});
				return nextTick(() => (dirty.value = false));
			})
			.finally(() => frappe.dom.unfreeze());
	}
	function load_latest() {
		forget_version();
		return replace_from_server(__("Loading…"), () => {}, __("Latest version loaded")).then(
			() => [...frappe.ui.open_dialogs].reverse().forEach((dialog) => dialog.hide())
		);
	}

	// an autosave already in flight will move `modified` on; wait it out so an
	// explicit write reads the fresh stamp instead of being rejected as stale
	function after_autosave() {
		return Promise.resolve(autosave_promise).catch(() => {});
	}
	// a write that replaces the loaded format: freeze so an edit made during the
	// round trip isn't silently erased when fetch() swaps the layout, then re-arm
	// autosave the way a deliberate reset should
	function replace_from_server(freeze_label, request, message, fetch_options) {
		frappe.dom.freeze(freeze_label);
		draft_epoch++;
		applying = true;
		return after_autosave()
			.then(request)
			.then(() => fetch(fetch_options))
			.then(() => after_replace())
			.then(() => {
				autosave_stopped = false;
				save_failed.value = false;
				frappe.show_alert({ message, indicator: "green" });
			})
			.finally(() => {
				applying = false;
				frappe.dom.unfreeze();
			});
	}
	function save_changes() {
		if (viewing_version.value) {
			frappe.show_alert({
				message: __("Go back to the current version before applying"),
				indicator: "orange",
			});
			return Promise.resolve();
		}
		const has_changes =
			dirty.value || has_draft.value || letterhead_unsaved.value || saving_count.value;
		if (!has_changes) {
			frappe.show_alert({ message: __("No changes in document"), indicator: "orange" });
			return Promise.resolve();
		}
		saving_count.value++;
		return replace_from_server(
			__("Applying…"),
			() =>
				save_letterhead().then(() =>
					call("apply_draft", {
						data: get_preview_format_doc(),
						modified: print_format.value.modified,
					})
				),
			__("Applied"),
			{ keep_history: true }
		)
			.catch(() => (save_failed.value = dirty.value || letterhead_unsaved.value))
			.finally(() => saving_count.value--);
	}
	// the letterhead goes first so apply-time validation reads its live state
	let letterhead_push = Promise.resolve();
	function push_letterhead(doc) {
		// one at a time — the manual save and the autosave can both ask, and the
		// second would carry the timestamp the first is about to move
		const run = () => {
			const snapshot = () =>
				Object.fromEntries(LETTERHEAD_EDITED_FIELDS.map((key) => [key, doc[key]]));
			let sent = snapshot();
			return letterhead_request(doc, "PATCH", { args: doc, json: true, silent: true })
				.catch((xhr) => {
					if (xhr?.responseJSON?.errors?.[0]?.type !== "TimestampMismatchError")
						throw xhr;
					// not frappe.db.get_doc: that syncs the reply into locals, and the
					// letter head the inspector is bound to is that very object
					sent = snapshot();
					return letterhead_request(doc, "GET").then((r) => {
						Object.assign(doc, r.data, sent);
						return letterhead_request(doc, "PATCH", {
							args: doc,
							json: true,
							silent: true,
						});
					});
				})
				.then((r) => {
					doc.modified = r.data.modified;
					// an edit made while the request was in flight is still unsaved
					doc._dirty = LETTERHEAD_EDITED_FIELDS.some((key) => doc[key] !== sent[key]);
					failed_letterheads.value = failed_letterheads.value.filter((d) => d !== doc);
					return r;
				});
		};
		letterhead_push = letterhead_push.then(run, run);
		return letterhead_push;
	}
	function letterhead_request(doc, type, opts = {}) {
		return frappe.call({
			url: `/api/v2/document/Letter%20Head/${encodeURIComponent(doc.name)}/`,
			type,
			api_version: "v2",
			...opts,
		});
	}
	function unsaved_letterheads() {
		const docs = new Set([...failed_letterheads.value, letterhead.value]);
		return [...docs].filter((doc) => doc?._dirty);
	}
	function find_failed_letterhead(name) {
		return failed_letterheads.value.find((doc) => doc.name === name);
	}
	function save_letterhead() {
		return Promise.all(unsaved_letterheads().map(push_letterhead));
	}
	function autosave_letterhead_now() {
		return Promise.all(unsaved_letterheads().map(autosave_one_letterhead));
	}
	function autosave_one_letterhead(doc) {
		saving_count.value++;
		return push_letterhead(doc)
			.catch((xhr) => {
				if (!failed_letterheads.value.length) {
					report_failure(
						xhr,
						__("The latest changes to this letter head are not saved.")
					);
				}
				if (!failed_letterheads.value.includes(doc)) failed_letterheads.value.push(doc);
				if (can_retry(xhr)) retry_later();
			})
			.finally(() => saving_count.value--);
	}
	const autosave_letterhead = frappe.utils.debounce(autosave_letterhead_now, 3000);
	function flush_letterhead() {
		autosave_letterhead.cancel();
		return autosave_letterhead_now();
	}
	function server_message(xhr) {
		let r = xhr?.responseJSON;
		if (!r && xhr?.responseText) {
			try {
				r = JSON.parse(xhr.responseText);
			} catch {
				r = null;
			}
		}
		try {
			const messages = JSON.parse(r?._server_messages || "[]").map(
				(m) => JSON.parse(m).message
			);
			if (messages.length) return messages.join("<br>");
		} catch {
			// not a frappe error payload
		}
		const errors = (r?.errors || []).map((e) => e.message).filter(Boolean);
		if (errors.length) return errors.join("<br>");
		if (r?.exception) return frappe.utils.escape_html(r.exception);
		return r?.exc_type || r?.errors?.[0]?.type || xhr?.statusText || "";
	}
	function report_failure(
		xhr,
		message = __("The latest changes to this print format are not saved.")
	) {
		last_error.value = can_retry(xhr)
			? __("The server cannot be reached right now. The editor will keep trying.")
			: server_message(xhr);
		if (save_failed.value) return;
		frappe.msgprint({
			title: __("Autosave failed"),
			indicator: "red",
			message: message + (last_error.value ? `<br><br>${last_error.value}` : ""),
		});
	}
	function resume_autosave() {
		if (!autosave_stopped) return;
		autosave_stopped = false;
		autosave();
	}
	function can_retry(xhr) {
		return RETRY_STATUSES.includes(xhr?.status);
	}
	function is_stale(xhr) {
		return xhr?.responseJSON?.exc_type === "TimestampMismatchError";
	}
	function retry_if_possible(xhr) {
		if (can_retry(xhr) || is_stale(xhr)) retry_later();
	}
	function retry_later() {
		clearTimeout(retry_timer);
		retry_timer = setTimeout(retry_failed_saves, retry_delay);
		retry_delay = Math.min(retry_delay * 2, MAX_RETRY_DELAY);
	}
	function retry_failed_saves() {
		clearTimeout(retry_timer);
		if (conflict || !navigator.onLine) return;
		resume_autosave();
		if (failed_letterheads.value.length) autosave_letterhead();
	}
	window.addEventListener("online", retry_failed_saves);
	onUnmounted(() => {
		clearTimeout(retry_timer);
		window.removeEventListener("online", retry_failed_saves);
	});
	// one last attempt before leaving; rejects with the server message when the
	// changes are still unsaved so the caller can warn instead of dropping them
	function flush() {
		autosave.cancel();
		autosave_letterhead.cancel();
		return autosave_letterhead_now()
			.then(after_autosave)
			.then(() => {
				if (viewing_version.value || applying) return;
				if (dirty.value) {
					autosave_stopped = false;
					autosave_changes();
				}
				return after_autosave();
			})
			.then(() => conflict)
			.then(() => {
				if (
					save_failed.value ||
					letterhead_unsaved.value ||
					(dirty.value && !viewing_version.value)
				) {
					return Promise.reject(last_error.value);
				}
			});
	}
	function autosave_changes() {
		if (!dirty.value || autosave_stopped || viewing_version.value) return;
		if (applying || autosave_inflight || document.body.classList.contains("pfb-dragging")) {
			autosave();
			return;
		}
		autosave_inflight = true;
		dirty.value = false;
		saving_count.value++;
		const epoch = draft_epoch;
		const data = get_preview_format_doc();
		autosave_promise = frappe
			.call({
				method: "frappe.printing.doctype.print_format.print_format.save_draft",
				args: {
					name,
					data,
					modified: print_format.value.modified,
				},
				silent: true,
			})
			.then((r) => {
				// sync only the stamp — the user may have kept editing mid-request
				const was_dirty = dirty.value;
				print_format.value.modified = r.message;
				if (epoch !== draft_epoch) return;
				has_draft.value = true;
				if (!was_dirty) nextTick(() => (dirty.value = false));
			})
			.then(() => {
				save_failed.value = false;
				last_error.value = "";
				unconfirmed_draft = null;
				retry_delay = RETRY_DELAY;
			})
			.catch((xhr) => {
				dirty.value = true;
				// an apply landed first and moved the timestamp on — not a failure
				if (epoch !== draft_epoch) return;
				if (is_stale(xhr)) {
					resolve_conflict();
					return;
				}
				autosave_stopped = true;
				report_failure(xhr);
				save_failed.value = true;
				if (can_retry(xhr)) {
					unconfirmed_draft = clone_plain(data);
					retry_later();
				}
			})
			.always(() => {
				autosave_inflight = false;
				saving_count.value--;
			});
	}
	const autosave = frappe.utils.debounce(autosave_changes, 3000);

	return {
		saving_count,
		save_failed,
		letterhead_unsaved,
		has_draft,
		save_status,
		call_format: call,
		after_autosave,
		replace_from_server,
		save_changes,
		save_letterhead,
		autosave_letterhead,
		flush_letterhead,
		find_failed_letterhead,
		autosave,
		resume_autosave,
		flush,
	};
}
