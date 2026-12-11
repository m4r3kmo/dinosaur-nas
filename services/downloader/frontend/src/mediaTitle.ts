export function sanitizeMediaTitle(
  value: string,
  replaceSlashes = false
): string {
  let title = value.trim();

  if (replaceSlashes) {
    title = title.replace(/[/\\]+/g, "-");
  }

  return title
    .replace(/[<>"?*]+/g, "")
    .trim()
    .replace(/\.+$/, "")
    .trim()
    .replace(/^\s*[:|]+\s*/, "")
    .replace(/\s*[:|]+\s*$/, "")
    .replace(/\s*(?:-\s*)*[:|]+\s*(?:-\s*)*/g, " - ")
    .replace(/\s+/g, " ")
    .trim()
    .replace(/\.+$/, "")
    .trim();
}
