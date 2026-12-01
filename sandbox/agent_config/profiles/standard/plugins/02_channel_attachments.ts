/** Stage router-authorized incoming files in the receiving workspace before inference.
 * The native channel tier cannot write the workspace. The file-tool tier already has
 * read-only access to channel/inbox; it copies only paths granted to this session.
 */
import type { Plugin } from "@opencode-ai/plugin";
import { constants } from "node:fs";
import { copyFile, lstat, mkdtemp, realpath } from "node:fs/promises";
import { basename, dirname, join, relative, resolve, isAbsolute, sep } from "node:path";

function within(root: string, path: string) {
  const rel = relative(root, path);
  return rel !== "" && rel !== ".." && !rel.startsWith(`..${sep}`) && !isAbsolute(rel);
}
async function copyGrantedAttachments(workspace: string, inbox: string, paths: string[]) {
  if ((await lstat(workspace)).isSymbolicLink()) throw new Error("Attachment workspace is a link");
  const root = await realpath(workspace);
  const sourceRoot = resolve(inbox);
  // The broker owns the inbox root and its parents. The file-tool tier may traverse
  // the channel parent but cannot stat it. Validate the inbox and every descendant.
  for (const path of [sourceRoot]) {
    if ((await lstat(path)).isSymbolicLink()) throw new Error("Attachment inbox is a link");
  }
  const validated: string[] = [];
  for (const source of paths) {
    if (!within(sourceRoot, resolve(source))) throw new Error("Attachment is outside the inbox");
    let current = sourceRoot;
    for (const piece of relative(sourceRoot, resolve(source)).split(sep)) {
      current = join(current, piece);
      if ((await lstat(current)).isSymbolicLink()) throw new Error("Attachment source is a link");
    }
    if (!(await lstat(source)).isFile()) throw new Error("Attachment is not a file");
    validated.push(source);
  }
  const dest = await mkdtemp(join(root, "channel-uploads-"));
  if ((await lstat(dest)).isSymbolicLink() || !within(root, await realpath(dest))) throw new Error("Invalid attachment destination");
  const mapped: Record<string, string> = {};
  for (const source of validated) {
    const target = join(dest, basename(source));
    await copyFile(source, target, constants.COPYFILE_EXCL);
    mapped[source] = target;
  }
  return mapped;
}

export const ChannelAttachments: Plugin = async ({ directory }) => ({
  "chat.message": async (input, output) => {
    const token = process.env.OPENCODE_ROUTER_SCOPED_TOKEN;
    if (!token) return; // Container router stages files itself.
    const marker = /^<superclaw-attachment-transfer nonce="([a-f0-9-]{36})"\/>\n/;
    for (const part of output.parts) {
      if (part.type !== "text") continue;
      const match = marker.exec(part.text);
      if (!match) continue;
      const originalText = part.text;
      // OpenCode logs chat.message hook errors and continues inference. Remove the
      // capability and inaccessible paths before any operation that can fail.
      part.text = "The attached file could not be transferred into this workspace. Tell the user the attachment transfer failed and ask them to resend it. Do not claim to have read the file or try other paths.";
      const port = process.env.OPENCODE_ROUTER_HEALTH_PORT;
      if (!port || !/^\d+$/.test(port)) throw new Error("Channel transfer service unavailable");
      const response = await fetch(`http://127.0.0.1:${port}/attachments/claim`, {
        method: "POST", headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ nonce: match[1], sessionID: input.sessionID }),
        signal: AbortSignal.timeout(10_000), redirect: "error",
      });
      if (!response.ok) throw new Error("Channel attachment transfer was not authorized");
      const grant = await response.json() as { workspace: string; paths: string[] };
      if (relative(resolve(directory), resolve(grant.workspace)) !== "") throw new Error("Attachment workspace mismatch");
      const data = process.env.XDG_DATA_HOME;
      if (!data || basename(data).toLowerCase() !== "file_tool") throw new Error("Native attachment inbox unavailable");
      const mapping = await copyGrantedAttachments(directory, join(dirname(data), "channel", "inbox"), grant.paths);
      let text = originalText.slice(match[0].length);
      for (const [source, target] of Object.entries(mapping)) text = text.split(source).join(target);
      part.text = text;
    }
  },
});
export default Object.assign(ChannelAttachments, { copyGrantedAttachments });
