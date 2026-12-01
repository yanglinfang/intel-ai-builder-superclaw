import { test, expect } from "bun:test";
import { mkdtemp, mkdir, writeFile, readFile, symlink, rm } from "node:fs/promises";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { stageInboundAttachments } from "../../src/inbound-workspace.js";

async function fixture(run: (f: any) => Promise<void>) {
  const root = await mkdtemp(join(tmpdir(), "channel-stage-test-"));
  const workspace = join(root, "workspace"), mediaDir = join(root, "media");
  const sourceDir = join(mediaDir, "inbound", "2026-11-30", "telegram", "identity", "peer");
  await mkdir(workspace); await mkdir(sourceDir, { recursive: true });
  const source = join(sourceDir, "upload.png"); await writeFile(source, "fixture");
  const input = { workspace, mediaDir, channel: "telegram", identityId: "identity", peerId: "peer", parts: [{ type: "media", media: { id: "id", source: "telegram", kind: "image", status: "ready", filePath: source, filename: "../../outside.png" } }] };
  try { await run({ root, workspace, source, input }); }
  finally { await rm(root, { recursive: true, force: true }); }
}
test("stages bytes under bound workspace without changing inbox or original parts", () => fixture(async ({ input, source, workspace }) => {
  const parts = await stageInboundAttachments(input);
  const path = (parts![0] as any).media.filePath;
  expect(path.startsWith(workspace)).toBe(true);
  expect(await readFile(path, "utf8")).toBe("fixture");
  expect(input.parts[0].media.filePath).toBe(source);
  expect(await readFile(source, "utf8")).toBe("fixture");
}));
test("repeated filenames never overwrite a previous upload", () => fixture(async ({ input }) => {
  const a = await stageInboundAttachments(input), b = await stageInboundAttachments(input);
  expect((a![0] as any).media.filePath).not.toBe((b![0] as any).media.filePath);
}));
test("rejects attachments from another chat", () => fixture(async ({ input }) => {
  await expect(stageInboundAttachments({ ...input, peerId: "other" })).rejects.toThrow("does not belong");
}));
test("rejects outside inbox paths", () => fixture(async ({ input, root }) => {
  input.parts[0].media.filePath = join(root, "secret.png");
  await expect(stageInboundAttachments(input)).rejects.toThrow("does not belong");
}));
test("rejects a workspace junction", () => fixture(async ({ input, root, workspace }) => {
  const link = join(root, "linked-workspace"); await symlink(workspace, link, "junction");
  await expect(stageInboundAttachments({ ...input, workspace: link })).rejects.toThrow("junction");
}));
test("rejects an inbox partition junction", () => fixture(async ({ input, root }) => {
  const peerDir = join(input.mediaDir, "inbound", "2026-11-30", "telegram", "identity", "peer");
  await rm(peerDir, { recursive: true });
  const external = join(root, "external"); await mkdir(external); await writeFile(join(external, "upload.png"), "secret");
  await symlink(external, peerDir, "junction");
  await expect(stageInboundAttachments(input)).rejects.toThrow("junction");
}));
test("text-only and failed downloads need no filesystem access", async () => {
  const parts: any = [{ type: "text", text: "hello" }, { type: "media", media: { status: "failed", error: "download failed" } }];
  expect(await stageInboundAttachments({ parts, workspace: "missing", mediaDir: "missing", channel: "telegram", identityId: "id", peerId: "peer" })).toBe(parts);
});
