import { test, expect } from "bun:test";
import { mkdtemp, mkdir, writeFile, readFile, rm, symlink } from "node:fs/promises";
import { join } from "node:path";
import { tmpdir } from "node:os";
import net from "node:net";
import { stageInboundAttachments, grantInboundAttachments, claimInboundAttachments } from "../../src/inbound-workspace.js";
import { startHealthServer } from "../../src/health.js";
import plugin from "../../../agent_config/profiles/standard/plugins/02_channel_attachments.ts";

async function fixture(run: (f: any) => Promise<void>) {
  const root = await mkdtemp(join(tmpdir(), "attachment-handoff-"));
  const workspace = join(root, "workspace"), data = join(root, "data", "file_tool");
  const mediaDir = join(root, "data", "channel", "inbox");
  const sourceDir = join(mediaDir, "inbound", "2026-12-01", "telegram", "identity", "peer");
  await mkdir(workspace); await mkdir(data, {recursive:true}); await mkdir(sourceDir, {recursive:true});
  const source = join(sourceDir, "test.png"); await writeFile(source, "exact uploaded bytes");
  const parts: any = [{type:"media",media:{kind:"image",status:"ready",filePath:source}}];
  const input = {workspace, mediaDir, channel:"telegram",identityId:"identity",peerId:"peer",parts,deferCopy:true};
  try { await run({root,workspace,data,mediaDir,source,parts,input}); }
  finally { await rm(root,{recursive:true,force:true}); }
}
const nonce = (marker: string) => /nonce="([^"]+)"/.exec(marker)![1]!;

test("isolated router validates inbox without opening workspace", () => fixture(async ({input,parts}) => {
  expect(await stageInboundAttachments({...input,workspace:"Z:/no-access-or-existing-workspace"})).toEqual(parts);
}));
test("transfer grant is bound to a session and cannot be guessed", () => fixture(async ({workspace,parts}) => {
  const key=nonce(grantInboundAttachments("session-a",workspace,parts));
  expect(()=>claimInboundAttachments(key,"session-b")).toThrow("unavailable");
  expect(()=>claimInboundAttachments("unknown","session-a")).toThrow("unavailable");
  expect(claimInboundAttachments(key,"session-a").workspace).toBe(workspace);
}));
test("agent copies exactly granted bytes without overwriting repeated uploads", () => fixture(async ({workspace,mediaDir,source}) => {
  const a=await plugin.copyGrantedAttachments(workspace,mediaDir,[source]);
  const b=await plugin.copyGrantedAttachments(workspace,mediaDir,[source]);
  expect(a[source]).not.toBe(b[source]);
  expect(await readFile(a[source]!,"utf8")).toBe("exact uploaded bytes");
}));
test("agent rejects outside inbox, junctions, and workspace links", () => fixture(async ({root,workspace,mediaDir,source}) => {
  const secret=join(root,"private.txt"); await writeFile(secret,"private");
  await expect(plugin.copyGrantedAttachments(workspace,mediaDir,[secret])).rejects.toThrow("outside");
  const linked=join(mediaDir,"linked"); await symlink(root,linked,"junction");
  await expect(plugin.copyGrantedAttachments(workspace,mediaDir,[join(linked,"private.txt")])).rejects.toThrow("link");
  const workspaceLink=join(root,"workspace-link");await symlink(workspace,workspaceLink,"junction");
  await expect(plugin.copyGrantedAttachments(workspaceLink,mediaDir,[source])).rejects.toThrow("link");
}));
test("authenticated HTTP handoff rewrites prompt before model inference", () => fixture(async ({workspace,mediaDir,data,source,input}) => {
  const probe=net.createServer();await new Promise<void>(r=>probe.listen(0,"127.0.0.1",r));
  const port=(probe.address() as net.AddressInfo).port;await new Promise<void>(r=>probe.close(()=>r()));
  const logger:any={info(){},error(){},warn(){},debug(){}};
  const stop=await startHealthServer(port,()=>({ok:true,opencode:{url:"",healthy:true},channels:{telegram:true,slack:false,whatsapp:false},config:{groupsEnabled:false}}),logger,{},"admin",{token:"scoped"});
  const env={OPENCODE_ROUTER_SCOPED_TOKEN:process.env.OPENCODE_ROUTER_SCOPED_TOKEN,OPENCODE_ROUTER_HEALTH_PORT:process.env.OPENCODE_ROUTER_HEALTH_PORT,XDG_DATA_HOME:process.env.XDG_DATA_HOME};
  try {
    process.env.OPENCODE_ROUTER_SCOPED_TOKEN="scoped";process.env.OPENCODE_ROUTER_HEALTH_PORT=String(port);process.env.XDG_DATA_HOME=data;
    const parts=await stageInboundAttachments(input), marker=grantInboundAttachments("session-a",workspace,parts);
    const url=`http://127.0.0.1:${port}/attachments/claim`;
    expect((await fetch(url,{method:"POST",body:"{}"})).status).toBe(401);
    expect((await fetch(url,{method:"POST",headers:{Authorization:"Bearer scoped"},body:JSON.stringify({nonce:nonce(marker),sessionID:"wrong"})})).status).toBe(403);
    const hooks=await plugin({directory:workspace} as any);
    const output:any={parts:[{type:"text",text:`${marker}\nOCR path=${source}`} ]};
    await hooks["chat.message"]!({sessionID:"session-a"} as any,output);
    expect(output.parts[0].text).not.toContain(source);
    expect(output.parts[0].text).not.toContain("transfer nonce");
    expect(await readFile(output.parts[0].text.slice("OCR path=".length),"utf8")).toBe("exact uploaded bytes");
    const wrong=await plugin({directory:mediaDir} as any);
    const failed:any = {parts:[{type:"text",text:`${marker}\n${source}`} ]};
    await expect(wrong["chat.message"]!({sessionID:"session-a"} as any,failed)).rejects.toThrow("workspace mismatch");
    expect(failed.parts[0].text).toContain("transfer failed");
    expect(failed.parts[0].text).not.toContain(source);
    expect(failed.parts[0].text).not.toContain(nonce(marker));
  } finally { stop(); for(const [k,v] of Object.entries(env)) {if(v===undefined) delete process.env[k];else process.env[k]=v;} }
}));
