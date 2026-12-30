/**
 * The API counts text in Unicode code points, as Python does. JavaScript strings count UTF-16 units, where one emoji is
 * two. Slicing with the API's numbers directly would shift every mark after such a character.
 */

export interface Piece {
  text: string;
  marked: boolean;
}

/** `text.slice(start, end)`, with positions in code points. */
export function sliceByCodePoint(text: string, start: number, end: number): string {
  return text.slice(unitIndex(text, start), unitIndex(text, end));
}

export function codePointLength(text: string): number {
  let length = 0;
  for (let i = 0; i < text.length; i += (text.codePointAt(i) ?? 0) > 0xffff ? 2 : 1) length += 1;
  return length;
}

function unitIndex(text: string, codePoints: number): number {
  let index = 0;
  for (let left = codePoints; left > 0 && index < text.length; left -= 1)
    index += (text.codePointAt(index) ?? 0) > 0xffff ? 2 : 1;
  return index;
}

/** Cut a text into marked and unmarked pieces. Marks may overlap, touch, or reach over the ends of the text. */
export function pieces(text: string, marks: readonly (readonly [number, number])[]): Piece[] {
  const length = codePointLength(text);
  const joined: [number, number][] = [];
  for (const [from, to] of [...marks].sort((a, b) => a[0] - b[0])) {
    const start = Math.max(0, from);
    const end = Math.min(length, to);
    if (start >= end) continue;
    const last = joined.at(-1);
    if (last && start <= last[1]) last[1] = Math.max(last[1], end);
    else joined.push([start, end]);
  }
  const result: Piece[] = [];
  let at = 0;
  for (const [start, end] of joined) {
    if (start > at) result.push({ text: sliceByCodePoint(text, at, start), marked: false });
    result.push({ text: sliceByCodePoint(text, start, end), marked: true });
    at = end;
  }
  if (at < length) result.push({ text: sliceByCodePoint(text, at, length), marked: false });
  return result;
}
