import { call, toast } from "frappe-ui";
import { onScopeDispose, ref, watch } from "vue";
import type { Ref } from "vue";
import { getSocketInstance, subscribeToDoc } from "../../socket";
import { translate as __ } from "../../utils/translate";
import { diffTags, parseTags } from "./tagBatch";
import type { TagPickerProps, TagRecord } from "./types";

const API = "frappe.desk.doctype.tag.tag";

/**
 * A TagPicker's tags and its editing session. The session opens with `open` and ends
 * once `open` and `colorOpen` are both false; the end sends one add/remove batch.
 */
export function useTagSession(
  props: TagPickerProps,
  open: Ref<boolean>,
  colorOpen: Ref<boolean>,
  onSaved: (tags: string[]) => void,
) {
  // savedTags: the document's tags on the server; localTags: the session's working copy
  const savedTags = ref<string[]>([]);
  const localTags = ref<string[]>([]);
  const appliedAtOpen = ref<string[]>([]);
  // colour for a not-yet-created tag; the server applies colour on create only
  const pendingColors = ref<Record<string, string>>({});
  // get_tags_for_app skips applied tags of other apps; a tag has one colour everywhere
  const appliedColors = ref<Record<string, string>>({});
  let session = { doctype: props.doctype, docname: props.docname };
  // saves run one at a time, so an older answer never lands after a newer one
  let saveQueue = Promise.resolve();
  let pendingSaves = 0;
  // bumped when a save starts and ends, so a reload that overlapped one is dropped
  let saveCount = 0;
  // only the newest reload may land; reloads can answer out of order
  let fetchSeq = 0;

  // a save and the parent's echo of it both reset savedTags in one tick; ask once per colour
  const colorsAsked = new Set<string>();

  async function loadAppliedColors(names: string[]) {
    const missing = names.filter(
      (name) => !(name in appliedColors.value) && !colorsAsked.has(name),
    );
    if (!missing.length) return;
    missing.forEach((name) => colorsAsked.add(name));
    try {
      const rows = await call<TagRecord[]>("frappe.client.get_list", {
        doctype: "Tag",
        filters: { name: ["in", missing] },
        fields: ["name", "color"],
        limit_page_length: 0,
      });
      const colors = Object.fromEntries(rows.map((t) => [t.name, t.color]));
      appliedColors.value = {
        ...appliedColors.value,
        ...Object.fromEntries(missing.map((name) => [name, colors[name] ?? ""])),
      };
    } finally {
      missing.forEach((name) => colorsAsked.delete(name));
    }
  }

  function loadDocumentTags() {
    if (props.tags !== undefined) savedTags.value = parseTags(props.tags);
    else fetchDocumentTags();
  }

  async function fetchDocumentTags() {
    const { doctype, docname } = props;
    const seq = ++fetchSeq;
    const saves = saveCount;
    const doc = await call<{ _user_tags?: string } | undefined>(
      "frappe.client.get_value",
      { doctype, fieldname: "_user_tags", filters: docname },
    );
    if (
      props.doctype === doctype &&
      props.docname === docname &&
      seq === fetchSeq &&
      saves === saveCount &&
      !pendingSaves
    ) {
      savedTags.value = parseTags(doc?._user_tags);
    }
  }

  /** Refuses (with a toast) a name the `_user_tags` column cannot hold. */
  function acceptsTagName(tag: string) {
    // _user_tags is a comma-separated column; a comma would split the tag apart
    if (!tag.includes(",")) return true;
    toast.error(__("Tag cannot contain commas"));
    return false;
  }

  function syncTagChanges() {
    const next = localTags.value;
    const { added, removed } = diffTags(
      appliedAtOpen.value,
      next,
      pendingColors.value,
    );
    pendingColors.value = {};
    if (!added.length && !removed.length) {
      adoptServerTags();
      return;
    }
    // rebase so a session reopened mid-request doesn't resend this batch
    appliedAtOpen.value = [...next];
    const target = { ...session };
    pendingSaves++;
    saveCount++;
    saveQueue = saveQueue.then(() => saveBatch(target, added, removed));
  }

  async function saveBatch(
    { doctype, docname }: typeof session,
    added: ReturnType<typeof diffTags>["added"],
    removed: string[],
  ) {
    const isCurrent = () =>
      props.doctype === doctype && props.docname === docname;
    try {
      const result = await call<string>(`${API}.update_document_tags`, {
        doctype,
        docname,
        app: props.app,
        added,
        removed,
      });
      const tags = parseTags(result);
      if (isCurrent()) {
        savedTags.value = tags;
        onSaved(tags);
      }
    } catch (error: any) {
      toast.error(error?.messages?.join(", ") || __("Failed to update tags"));
      // a queued save will still answer; rolling back now would drop its chips
      if (pendingSaves === 1 && isCurrent())
        localTags.value = [...savedTags.value];
    } finally {
      pendingSaves--;
      saveCount++;
      // the picker moved to another document mid-save, and its load was dropped meanwhile
      if (!isCurrent() && !pendingSaves) loadDocumentTags();
    }
  }

  // mid-session this would make reka re-highlight the first checked row, and a
  // stale reload would briefly resurrect just-removed chips
  function adoptServerTags() {
    if (open.value || colorOpen.value || pendingSaves) return;
    const tags = savedTags.value;
    const local = localTags.value;
    if (tags.length === local.length && tags.every((t, i) => local[i] === t))
      return;
    localTags.value = [...tags];
  }

  watch(() => [props.doctype, props.docname, props.tags], loadDocumentTags, {
    immediate: true,
  });
  // immediate: tags known at mount are set before this watcher exists
  watch(savedTags, adoptServerTags, { immediate: true });
  watch(savedTags, loadAppliedColors, { immediate: true });

  watch(open, (isOpen) => {
    if (isOpen) {
      // mid-session the colour step still owns the batch; rebasing here would
      // drop whatever was unticked before the create started
      if (!colorOpen.value) {
        appliedAtOpen.value = [...localTags.value];
        session = { doctype: props.doctype, docname: props.docname };
      }
    } else if (!colorOpen.value) {
      // the create flow hands the session to the colour popover
      syncTagChanges();
    }
  });

  watch(colorOpen, (isOpen) => {
    if (!isOpen) syncTagChanges();
  });

  // Another user's save: reload even with a `tags` prop, as the parent may not.
  // No `onSaved` here: that is for this picker's own saves.
  const socket = getSocketInstance();
  const onDocUpdate = (payload: unknown) => {
    const { doctype, name } = payload as { doctype: string; name: string };
    if (doctype === props.doctype && name === props.docname)
      fetchDocumentTags();
  };
  watch(
    () => [props.doctype, props.docname],
    ([doctype, docname], _, onCleanup) =>
      onCleanup(subscribeToDoc(socket, doctype, docname)),
    { immediate: true },
  );
  socket?.on("doc_update", onDocUpdate);

  onScopeDispose(() => {
    socket?.off("doc_update", onDocUpdate);
    if (open.value || colorOpen.value) syncTagChanges();
  });

  return {
    localTags,
    appliedAtOpen,
    pendingColors,
    appliedColors,
    acceptsTagName,
  };
}
