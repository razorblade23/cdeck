/**
 * Whether a keydown is the page's, for its shortcuts: not one of a press made while something
 * is `over` the page. A key held down (`repeat`) belongs to whoever had its first press, so
 * `wasForPage`, the answer for the keydown before, carries over, also once nothing is over.
 */
export function isPageKey(repeat: boolean, over: boolean, wasForPage: boolean): boolean {
  return !over && (!repeat || wasForPage)
}
