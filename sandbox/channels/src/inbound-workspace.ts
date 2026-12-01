import { randomUUID } from "node:crypto";
import { constants } from "node:fs";
import { copyFile, lstat, mkdtemp, realpath } from "node:fs/promises";
import { basename, join, relative, resolve, sep } from "node:path";
import type { InboundMessagePart } from "./media.js";
import { isWithinRoot } from "./workspace-scope.js";

// Match MediaStore's inbox partitioning; never trust attachment filenames as paths.
const segment = (s: string) => s.replace(/[^a-zA-Z0-9_.-]+/g, "-").replace(/^-+|-+$/g, "") || "unknown";

export async function stageInboundAttachments(input: {
  parts?: InboundMessagePart[]; workspace: string; mediaDir: string;
  channel: string; identityId: string; peerId: string;
  deferCopy?: boolean;
}): Promise<InboundMessagePart[] | undefined> {
  if (!input.parts?.some(p => p.type === "media" && p.media.status === "ready")) return input.parts;
  const workspace = resolve(input.workspace);
  if (!input.deferCopy && (await lstat(workspace)).isSymbolicLink()) throw new Error("Attachment workspace cannot be a symbolic link or junction");
  const root = input.deferCopy ? workspace : await realpath(workspace);
  const inbox = resolve(input.mediaDir, "inbound");
  let destination: string | undefined;
  const result: InboundMessagePart[] = [];
  for (const part of input.parts) {
    if (part.type !== "media" || part.media.status !== "ready") { result.push(part); continue; }
    if (!part.media.filePath) throw new Error("Downloaded attachment has no file path");
    const source = resolve(part.media.filePath);
    const pieces = relative(inbox, source).split(sep);
    if (!isWithinRoot(inbox, source) || pieces.length !== 5 ||
        !/^\d{4}-\d{2}-\d{2}$/.test(pieces[0]!) ||
        pieces[1] !== segment(input.channel) || pieces[2] !== segment(input.identityId) ||
        pieces[3] !== segment(input.peerId)) throw new Error("Attachment does not belong to this channel chat");
    // Reject links at every level below the trusted media directory.
    let current = resolve(input.mediaDir);
    for (const piece of ["inbound", ...pieces]) {
      current = join(current, piece);
      if ((await lstat(current)).isSymbolicLink()) throw new Error("Attachment inbox contains a symbolic link or junction");
    }
    if (!(await lstat(source)).isFile()) throw new Error("Attachment is not a regular file");
    if (input.deferCopy) { result.push(part); continue; }
    if (!destination) destination = await mkdtemp(join(root, "channel-uploads-"));
    if ((await lstat(destination)).isSymbolicLink() || !isWithinRoot(root, await realpath(destination)))
      throw new Error("Attachment destination escaped the workspace");
    const filePath = join(destination, basename(source));
    await copyFile(source, filePath, constants.COPYFILE_EXCL);
    result.push({ ...part, media: { ...part.media, filePath } });
  }
  return result;
}

// Only the router creates grants, after pairing/workspace checks and inbox validation.
// The file-tool tier redeems one using its existing scoped bearer. No workspace ACL is changed.
const grants = new Map<string, { sessionID: string; workspace: string; paths: string[]; expires: number }>();
export function grantInboundAttachments(sessionID: string, workspace: string, parts: InboundMessagePart[] | undefined): string {
  const paths = (parts ?? []).flatMap(p => p.type === "media" && p.media.status === "ready" && p.media.filePath ? [p.media.filePath] : []);
  if (!paths.length) return "";
  for (const [key, grant] of grants) if (grant.expires < Date.now()) grants.delete(key);
  if (grants.size >= 1024) throw new Error("Too many pending attachment transfers");
  const nonce = randomUUID();
  grants.set(nonce, { sessionID, workspace, paths, expires: Date.now() + 300_000 });
  return `<superclaw-attachment-transfer nonce="${nonce}"/>`;
}
export function claimInboundAttachments(nonce: string, sessionID: string) {
  const grant = grants.get(nonce);
  if (!grant || grant.expires < Date.now() || grant.sessionID !== sessionID) throw new Error("Attachment transfer unavailable for this session");
  // Keep the grant until expiry to allow transport retries; each staging directory is exclusive.
  return { workspace: grant.workspace, paths: [...grant.paths] };
}
