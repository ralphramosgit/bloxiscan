/** The Bloxiscan mark (dealt: dots): three points and a block. */
export function Mark({ size = 22 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <circle cx="6.5" cy="6.5" r="4.5" />
      <circle cx="17.5" cy="6.5" r="4.5" />
      <circle cx="6.5" cy="17.5" r="4.5" />
      <rect x="13" y="13" width="9" height="9" rx="1.5" />
    </svg>
  );
}

/** The drawn arrow: the last child of a button or link that moves you on. */
export function Arrow() {
  return (
    <svg className="m-arrow" viewBox="0 0 12 12" aria-hidden="true">
      <path className="m-arrow__stem" d="M1 6h8" />
      <path className="m-arrow__head" d="M4.5 2.5 8 6l-3.5 3.5" />
    </svg>
  );
}

/*
 * Real marks from Simple Icons 16.30.0 (CC0), fetched with tasteskill's icons.mjs into
 * public/icons (see icons-credits.json). Roblox's mark is black, so on this dark ground it is
 * drawn in the text colour; Roblox Studio keeps its brand blue.
 */
export function RobloxMark({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M18.926 23.998 0 18.892 5.075.002 24 5.108ZM15.348 10.09l-5.282-1.453-1.414 5.273 5.282 1.453z" />
    </svg>
  );
}

export function RobloxStudioMark({ size = 18 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="#00A2FF" aria-hidden="true">
      <path d="M 13.936 15.356 L 1.826 12.112 L 0 18.93 L 18.928 24 L 21.608 14.01 L 14.79 12.18 L 13.936 15.356 Z M 5.072 0 L 2.394 9.992 L 9.21 11.822 L 10.064 8.644 L 22.174 11.89 L 24 5.072 L 5.072 0 Z" />
    </svg>
  );
}
