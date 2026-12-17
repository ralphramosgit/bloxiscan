import type { Metadata } from "next";
import { Finish } from "./Finish";

export const metadata: Metadata = {
  title: "Signing in with Roblox",
  robots: { index: false },
};

/** Where Roblox sends the sign-in window back to (lib/roblox.ts). It hands over the code and closes. */
export default function RobloxCallback() {
  return (
    <div className="wrap" style={{ paddingBlock: "var(--s-8)", display: "grid", gap: "var(--s-3)" }}>
      <h1>Back to Bloxiscan</h1>
      <p className="muted">Your upload continues in the Bloxiscan tab. You can close this window.</p>
      <Finish />
    </div>
  );
}
