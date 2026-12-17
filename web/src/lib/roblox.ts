/**
 * Signing in with Roblox: OAuth 2.0 authorization code flow with PKCE, in a separate window so the
 * finished scan stays on the page. Roblox's own page asks for the password; this site only ever
 * gets a one-time code, which the backend trades for 15 minutes of permission to upload.
 *
 * The window ends on /roblox/callback/, which passes the code back over a BroadcastChannel.
 * (window.opener and popup.closed can't be used: a site may cut a window's ties to the page that
 * opened it, and then it looks closed while the visitor is still signing in.)
 */
import type { RobloxGrant } from "./api";

const AUTHORIZE_URL = "https://apis.roblox.com/oauth/v1/authorize";
const SCOPE = "openid asset:read asset:write";
export const ROBLOX_CHANNEL = "bloxiscan-roblox";
/** Registered as a redirect URL of the Roblox app, for every origin the site runs on. */
export const ROBLOX_CALLBACK = "/roblox/callback/";

/** What the callback page sends back: Roblox's query parameters. */
export interface RobloxReply {
  state: string | null;
  code: string | null;
  error: string | null;
}

function base64url(bytes: Uint8Array) {
  return btoa(String.fromCharCode(...bytes))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
}

const random = () => base64url(crypto.getRandomValues(new Uint8Array(32)));

/**
 * Opens Roblox's sign-in and resolves once the visitor has approved the upload. Call it straight
 * from a click, or the browser blocks the window. Abort the signal to stop waiting.
 */
export async function signInWithRoblox(clientId: string, signal: AbortSignal): Promise<RobloxGrant> {
  // opened before anything is awaited, while the click still counts
  const popup = window.open("", "bloxiscan-roblox", "popup,width=520,height=760");
  if (!popup) throw new Error("Your browser blocked the Roblox window. Allow pop-ups for this site, then try again.");

  const codeVerifier = random();
  const state = random();
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(codeVerifier));
  const url = new URL(AUTHORIZE_URL);
  url.search = new URLSearchParams({
    client_id: clientId,
    redirect_uri: window.location.origin + ROBLOX_CALLBACK,
    scope: SCOPE,
    response_type: "code",
    code_challenge: base64url(new Uint8Array(digest)),
    code_challenge_method: "S256",
    state,
    // on a shared computer, never upload to whoever signed in last; Roblox refuses a prompt
    // that leaves out consent
    prompt: "select_account consent",
  }).toString();

  return new Promise<RobloxGrant>((resolve, reject) => {
    const channel = new BroadcastChannel(ROBLOX_CHANNEL);
    const stop = () => {
      channel.close();
      signal.removeEventListener("abort", aborted);
    };
    const aborted = () => {
      stop();
      popup.close();
      reject(new DOMException("Aborted", "AbortError"));
    };
    if (signal.aborted) return aborted();
    signal.addEventListener("abort", aborted);
    channel.onmessage = ({ data }: MessageEvent<RobloxReply>) => {
      if (data?.state !== state) return; // another tab's sign-in, or not one of ours
      stop();
      if (data.code) resolve({ code: data.code, codeVerifier });
      else if (data.error === "access_denied") reject(new Error("The upload wasn\u2019t allowed on Roblox\u2019s page, so nothing was sent."));
      else reject(new Error("Roblox couldn\u2019t sign you in. Try again in a minute."));
    };
    popup.location.replace(url);
  });
}
