import { computed, onScopeDispose, shallowRef, toValue, watch } from "vue";
import type { MaybeRefOrGetter } from "vue";
import { call, createResource, frappeRequest, getCachedResource } from "frappe-ui";
import { resolveLinkFilters } from "../FormLayout/linkFilters";
import type { FieldMeta } from "./types";

/** One File attached to a record, as `get_filtered_attachments` returns it. */
export interface RecordAttachment {
  name: string;
  file_name: string;
  file_url: string;
  file_type?: string;
  file_size?: number;
  is_private?: 0 | 1;
  attached_to_field?: string | null;
  folder?: string;
  /** The address to open, encoded as desk's `get_file_url` does. */
  url: string;
  is_image: boolean;
}

export interface RecordAttachmentsSource {
  doctype: MaybeRefOrGetter<string | undefined>;
  name: MaybeRefOrGetter<string | undefined>;
  fieldname: MaybeRefOrGetter<string>;
  /** `["File", fieldname, operator, value]` rows. */
  filters: MaybeRefOrGetter<unknown[][]>;
  /** The record's `modified`; a change refetches. */
  modified?: MaybeRefOrGetter<unknown>;
}

const LOAD = "frappe.desk.form.load.get_filtered_attachments";
const REMOVE = "frappe.desk.form.utils.remove_attach";
// Desk's `is_image_file` plus the formats a browser draws; TIFF is left out, an <img> cannot show it.
const IMAGE = /\.(png|jpe?g|gif|webp|svg|bmp|avif)$/i;

type Resource = ReturnType<typeof createResource>;

/** The galleries on screen, by record: an upload or a delete in one refreshes every gallery of the record. */
const galleries = new Map<string, Set<() => Resource | null>>();

/**
 * A record's attached files, sorted by name. Cached per record, field and filters: a reopen draws
 * the cached list at once and refreshes behind it. `isFirstLoad` holds only while nothing is cached
 * and nothing failed.
 */
export function useRecordAttachments(source: RecordAttachmentsSource) {
  const resource = shallowRef<Resource | null>(null);
  const key = computed(() => {
    const doctype = toValue(source.doctype);
    const name = toValue(source.name);
    if (!doctype || !name) return null;
    return [
      LOAD,
      doctype,
      name,
      toValue(source.fieldname),
      toValue(source.filters),
    ];
  });

  watch(
    () => JSON.stringify(key.value),
    () => (resource.value = key.value ? load(key.value) : null),
    { immediate: true },
  );
  watch(
    () => toValue(source.modified),
    (now, before) => before !== undefined && now !== before && resource.value?.reload(),
  );

  const current = () => resource.value;
  const record = computed(() => key.value && `${key.value[1]}::${key.value[2]}`);
  watch(
    record,
    (now, before) => {
      if (before) galleries.get(before)?.delete(current);
      if (now) galleries.set(now, (galleries.get(now) ?? new Set()).add(current));
    },
    { immediate: true },
  );
  onScopeDispose(() => record.value && galleries.get(record.value)?.delete(current));

  const attachments = computed(() => toAttachments(resource.value?.data));
  const isFirstLoad = computed(() =>
    Boolean(resource.value && !resource.value.data && !resource.value.error),
  );
  // A failed refresh behind a cached list keeps the list.
  const error = computed(() =>
    resource.value?.data ? null : (resource.value?.error ?? null),
  );

  /** Refreshes every gallery of the record once: two galleries may share one resource. */
  function reload() {
    const peers = record.value ? galleries.get(record.value) : null;
    const resources = new Set([...(peers ?? [current])].map((peer) => peer()));
    return Promise.all([...resources].map((each) => each?.reload()));
  }

  async function remove(attachment: RecordAttachment) {
    await call(REMOVE, { fid: attachment.name });
    await reload();
  }

  return { attachments, isFirstLoad, error, reload, remove };
}

function load(key: unknown[]): Resource {
  // The record page's Details and side panel draw the same gallery: they share one request.
  const fetching = getCachedResource(key);
  if (fetching?.loading) return fetching;
  const [, doctype, name, , filters] = key;
  // Created with `auto`: a cached resource reloads, which is the refresh behind the cached list.
  return createResource({
    url: LOAD,
    method: "GET",
    params: { dt: doctype, dn: name, filters: JSON.stringify(filters) },
    cache: key,
    auto: true,
    resourceFetcher: frappeRequest,
  });
}

function toAttachments(rows: unknown): RecordAttachment[] {
  if (!Array.isArray(rows)) return [];
  return rows
    .map((row) => {
      const file_name = row.file_name || row.file_url || "";
      const url = fileUrl(row.file_url, file_name);
      return {
        ...row,
        file_name,
        url,
        is_image: IMAGE.test(url.split("?")[0]),
      };
    })
    .sort((a, b) => a.file_name.localeCompare(b.file_name));
}

/** Desk's `get_file_url`: a name-only file under /files, the address URI-encoded, `#` too for a local one. */
function fileUrl(fileUrl: string | undefined, fileName: string): string {
  const raw =
    fileUrl ||
    (fileName.startsWith("files/") ? `/${fileName}` : `/files/${fileName}`);
  const encoded = encodeURI(raw);
  return /^(https?:)?\/\//i.test(raw) ? encoded : encoded.replace(/#/g, "%23");
}

/**
 * The field's `link_filters` as File filter rows. In a FormLayout `field.filters` already holds
 * them resolved against the record (`resolveLayout`); outside one they are resolved here. An `eval:`
 * value that throws drops its row, as `resolveLinkFilters` does for a Link.
 */
export function attachmentFilters(
  field: FieldMeta,
  doc: Record<string, any>,
): unknown[][] {
  const filters = field.filters ?? resolveLinkFilters(field.linkFilters, doc);
  if (!filters) return [];
  if (Array.isArray(filters))
    return (filters as unknown[]).filter(Array.isArray).map(fileRow);
  return Object.entries(filters).map(([fieldname, rule]) =>
    Array.isArray(rule)
      ? ["File", fieldname, rule[0], rule[1]]
      : ["File", fieldname, "=", rule],
  );
}

// A script's list form may leave out the doctype, or the operator too.
function fileRow(row: unknown[]): unknown[] {
  if (row.length >= 4) return ["File", ...row.slice(1, 4)];
  return row.length === 3 ? ["File", ...row] : ["File", row[0], "=", row[1]];
}
