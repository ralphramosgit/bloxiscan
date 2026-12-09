import { API_URL } from "../config";
import { createHttpApi } from "./http";
import { mockApi } from "./mock";
import type { ScanApi } from "./types";

/** The HTTP client when NEXT_PUBLIC_API_URL is set at build time, else the in-browser mock. */
export const api: ScanApi = API_URL ? createHttpApi(API_URL) : mockApi;

export * from "./types";
