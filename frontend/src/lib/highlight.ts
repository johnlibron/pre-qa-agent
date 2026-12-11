export type Piece = { text: string; mark: boolean };

/** Split `body` around the first case-insensitive occurrence of `quote`, ignoring extra whitespace. */
export function highlight(body: string, quote: string | null | undefined): Piece[] {
  const needle = quote?.trim();
  if (!needle) return [{ text: body, mark: false }];
  const pattern = needle
    .split(/\s+/)
    .map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
    .join("\\s+");
  const found = new RegExp(pattern, "i").exec(body);
  if (!found) return [{ text: body, mark: false }];
  const start = found.index;
  const end = start + found[0].length;
  return [
    { text: body.slice(0, start), mark: false },
    { text: body.slice(start, end), mark: true },
    { text: body.slice(end), mark: false },
  ].filter((piece) => piece.text);
}
