"use client";

import { useEffect } from "react";
import { ROBLOX_CHANNEL, type RobloxReply } from "@/lib/roblox";

export function Finish() {
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    const reply: RobloxReply = { state: q.get("state"), code: q.get("code"), error: q.get("error") };
    if (!reply.state) return;
    // the code works once and for a minute, but keep it out of the history all the same
    window.history.replaceState(null, "", window.location.pathname);
    const channel = new BroadcastChannel(ROBLOX_CHANNEL);
    channel.postMessage(reply);
    channel.close();
    window.close();
  }, []);
  return null;
}
