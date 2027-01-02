// An Icon field stores bare names (`mail`, or a Custom Icon's `icon_name`), as desk does.
// Apps that store frappe-ui's `lucide-` class names convert at their edge.
const LUCIDE_PREFIX = "lucide-";

/** `lucide-mail` → `mail`; a bare name stays as it is. */
export function fromLucideName(value: string): string {
  return value.startsWith(LUCIDE_PREFIX)
    ? value.slice(LUCIDE_PREFIX.length)
    : value;
}

/** `mail` → `lucide-mail`; a prefixed name stays as it is. */
export function toLucideName(name: string): string {
  return name.startsWith(LUCIDE_PREFIX) ? name : `${LUCIDE_PREFIX}${name}`;
}
