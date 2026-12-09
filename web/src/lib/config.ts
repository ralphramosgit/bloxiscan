/** Scan API base URL, e.g. https://abc123.execute-api.eu-west-2.amazonaws.com/prod. Unset: the mock runs. */
export const API_URL = process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") || "";

/** Roblox accepts at most 20,000 triangles in one mesh. */
export const MAX_TRIANGLES = 20_000;

/** Height used when the user does not know the object's size. Resize in Studio afterwards. */
export const DEFAULT_HEIGHT_CM = 15;

/** The printable marker in public/downloads: a 10 cm ArUco square (DICT_4X4_50, id 0). */
export const MARKER_SIDE_CM = 10;
export const MARKER_HREF = "/downloads/bloxiscan-marker-10cm.png";

/** Roblox's conversion: 1 stud = 0.28 m. */
export const METRES_PER_STUD = 0.28;

/** Videos outside this range still upload; the form warns. */
export const VIDEO_SHORT_S = 20;
export const VIDEO_LONG_S = 300;
