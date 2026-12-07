import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { existsSync } from "node:fs";
import { join } from "node:path";

export default function (pi: ExtensionAPI) {
  pi.on("session_start", async ({ reason }, ctx) => {
    if (!ctx.isProjectTrusted() || !["startup", "new"].includes(reason)) return;
    const root = await pi.exec("git", ["rev-parse", "--show-toplevel"], { cwd: ctx.cwd });
    if (root.code !== 0) return;
    const cwd = root.stdout.trimEnd();
    const hook = join(cwd, ".githooks/session-start");
    if (!existsSync(hook)) return;

    const { stdout, stderr, code } = await pi.exec("sh", [hook], { cwd });
    const content = [stdout.trimEnd(), stderr.trimEnd(), code ? `SessionStart exited with status ${code}` : ""].filter(Boolean).join("\n");
    if (content) pi.sendMessage({ customType: "session-start", content, display: true });
  });
}
