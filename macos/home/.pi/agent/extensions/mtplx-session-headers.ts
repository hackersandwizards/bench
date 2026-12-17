import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

// MTPLX reuses its SSD SessionBank prompt cache per session id, across server restarts.
export default function (pi: ExtensionAPI) {
  pi.on("before_provider_headers", (event, ctx) => {
    if (ctx.model?.provider !== "local-mlx") return;
    event.headers["x-mtplx-session-id"] = ctx.sessionManager.getSessionId();
  });
}
