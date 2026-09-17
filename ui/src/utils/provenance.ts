/**
 * Provenance value formatting.
 *
 * A 64-character content hash rendered as a metric, with no statement of
 * purpose, was one of the two defects that motivated this work: it occupied the
 * visual weight of a headline result while telling a reader nothing. Hashes are
 * for comparing two runs, so a truncated head and tail is sufficient to do that
 * by eye, and the full value stays in the result store.
 */

const HASH_HEAD = 8;
const HASH_TAIL = 4;
// Shortest input worth abbreviating: below this, truncation saves nothing and
// only hides characters.
const MIN_ABBREVIATED_LENGTH = HASH_HEAD + HASH_TAIL + 4;

/** True for the hex digest shapes this UI receives (sha256, and any hex hash). */
export function isHashLike(value: string): boolean {
  return value.length >= MIN_ABBREVIATED_LENGTH && /^[0-9a-f]+$/i.test(value);
}

/** `bdb721a4d5…56ce` — head and tail retained, middle elided. */
export function abbreviateHash(value: string): string {
  if (!isHashLike(value)) return value;
  return `${value.slice(0, HASH_HEAD)}…${value.slice(-HASH_TAIL)}`;
}
