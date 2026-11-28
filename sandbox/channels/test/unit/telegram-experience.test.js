import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "bun:test";
import { startBridge } from "../../dist/bridge.js";
import { BridgeStore } from "../../dist/db.js";
import { TelegramPreview } from "../../dist/telegram-preview.js";
import { createTelegramAdapter } from "../../dist/telegram.js";
import { newUserMessageID } from "../../dist/telegram-turns.js";
import { createMemoryStore } from "./memory-store.js";

const logger = { child() { return this; }, info() {}, warn() {}, error() {}, debug() {} };
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(predicate) {
  for (let n = 0; n < 150; n++) { if (predicate()) return; await sleep(10); }
  throw new Error("condition timed out");
}

async function fixture(options = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "telegram-experience-"));
  const store = options.store ?? createMemoryStore();
  const sent = [], controls = [], prompts = [], forks = [], aborts = [], updates = [];
  const history = new Map();
  let counter = 0, release;
  const client = {
    global: { health: async () => ({ healthy: true }) },
    file: { list: async () => [], read: async () => ({ type: "text", content: "" }) },
    session: {
      create: async () => ({ id: `ses_${++counter}` }),
      get: async () => ({ permission: [] }),
      update: async input => { updates.push(input); return {}; },
      messages: async ({ sessionID }) => history.get(sessionID) ?? [],
      fork: async input => { forks.push(input); return { id: `ses_fork_${++counter}` }; },
      abort: async input => { aborts.push(input); release?.(); return true; },
      prompt: async input => {
        prompts.push(input);
        const messages = history.get(input.sessionID) ?? [];
        messages.push({ info: { id: input.messageID, role: "user" } });
        history.set(input.sessionID, messages);
        if (options.block && prompts.length === 1) await new Promise(resolve => { release = resolve; });
        return { parts: [{ type: "text", text: "answer" }] };
      },
    },
  };
  const adapter = { key: "telegram:default", name: "telegram", identityId: "default", maxTextLength: 4096,
    async start() {}, async stop() {}, async sendText(peer, text) { sent.push(text); },
    async telegramControls(peer, text, turn, action, message, token) {
      controls.push({ peer, text, turn, action, message, token }); return message ?? controls.length;
    },
  };
  const config = { configPath: path.join(dir, "config.json"), configFile: { version: 1 },
    opencodeUrl: "http://127.0.0.1:4096", opencodeDirectory: dir,
    telegramBots: options.private ? [{ id: "default", token: "fake", access: "private" }] : [], slackApps: [],
    dataDir: dir, dbPath: path.join(dir, "db.sqlite"), logFile: path.join(dir, "log"),
    toolUpdatesEnabled: false, groupsEnabled: false, permissionMode: "inherit", toolOutputLimit: 1200, logLevel: "silent" };
  const bridge = await startBridge(config, logger, undefined, { client, clientFactory: () => client, store,
    adapters: new Map([[adapter.key, adapter]]), disableEventStream: true, disableHealthServer: true });
  const send = (text, id, extra = {}) => bridge.dispatchInbound({ channel: "telegram", peerId: "123", text,
    telegram: { kind: "message", messageId: id, senderId: "123", privateChat: true, ...extra } });
  return { bridge, store, sent, controls, prompts, forks, aborts, updates, history, send, dir };
}

test("Telegram edits persist without running until confirmed, then fork before original prompt", async () => {
  const f = await fixture();
  try {
    await f.send("first", 10);
    const original = f.store.getTelegramTurn("default", "123", 10);
    await f.send("corrected", 10, { kind: "edit", editDate: 100 });
    assert.equal(f.prompts.length, 1);
    const saved = f.store.getTelegramTurn("default", "123", 10);
    assert.equal(saved.pendingEdit, "corrected");
    await f.send("", 10, { kind: "apply-edit", controlToken: saved.pendingEditToken });
    assert.equal(f.forks.length, 1);
    assert.equal(f.forks[0].messageID, original.userMessageID);
    assert.equal(f.prompts[1].parts[0].text, "corrected");
    assert.notEqual(f.prompts[0].sessionID, f.prompts[1].sessionID);
    assert.deepEqual(f.updates.at(-1).permission.map(p => p.action), ["deny", "deny"]);
    const latest = f.store.getTelegramTurn("default", "123", 10);
    assert.notEqual(latest.controlToken, original.controlToken);
    await f.send("", 10, { kind: "retry", controlToken: original.controlToken });
    assert.equal(f.prompts.length, 2, "old buttons cannot repeat a new run");
  } finally { await f.bridge.stop(); }
});

test("/retry is a bridge operation, not an agent prompt", async () => {
  const f = await fixture();
  try {
    await f.send("original task", 1);
    await f.send("/retry", 2);
    assert.equal(f.forks.length, 1);
    assert.equal(f.prompts[1].parts[0].text, "original task");
    assert.equal(f.prompts.some(p => p.parts[0].text === "/retry"), false);
  } finally { await f.bridge.stop(); }
});

test("Stop aborts the active prompt and invalidates queued work without recovery retries", async () => {
  const f = await fixture({ block: true });
  try {
    const first = f.send("long request", 1);
    await until(() => f.prompts.length === 1);
    const second = f.send("queued request", 2);
    await until(() => f.store.getTelegramTurn("default", "123", 2));
    await f.send("/stop", 3);
    await Promise.all([first, second]);
    assert.equal(f.aborts.length, 1);
    assert.equal(f.prompts.length, 1);
    assert.equal(f.sent.includes("answer"), false);
    assert.equal(f.store.getTelegramTurn("default", "123", 2).state, "stopped");
  } finally { await f.bridge.stop(); }
});

test("confirmed edit stops an active run before replay", async () => {
  const f = await fixture({ block: true });
  try {
    const first = f.send("original", 1);
    await until(() => f.prompts.length === 1);
    // dispatchInbound normally waits for the queue; a Telegram adapter itself does not.
    const edit = f.send("correction", 1, { kind: "edit", editDate: 10 });
    await until(() => f.store.getTelegramTurn("default", "123", 1)?.pendingEdit);
    const token = f.store.getTelegramTurn("default", "123", 1).pendingEditToken;
    await f.send("", 1, { kind: "apply-edit", controlToken: token });
    await Promise.all([first, edit]);
    assert.equal(f.aborts.length, 1);
    assert.equal(f.prompts.length, 2);
    assert.equal(f.prompts[1].parts[0].text, "correction");
  } finally { await f.bridge.stop(); }
});

test("duplicate delivery and out-of-order edits do not rerun or overwrite newer text", async () => {
  const f = await fixture();
  try {
    await f.send("first", 1); await f.send("first", 1);
    assert.equal(f.prompts.length, 1);
    await f.send("newer", 1, { kind: "edit", editDate: 20 });
    const token = f.store.getTelegramTurn("default", "123", 1).pendingEditToken;
    await f.send("older", 1, { kind: "edit", editDate: 10 });
    assert.equal(f.store.getTelegramTurn("default", "123", 1).pendingEdit, "newer");
    assert.equal(f.store.getTelegramTurn("default", "123", 1).pendingEditToken, token);
  } finally { await f.bridge.stop(); }
});

test("wrong sender and group controls do not run prompts", async () => {
  const f = await fixture();
  try {
    await f.send("task", 1);
    await f.send("/retry", 2, { senderId: "456" });
    await f.send("", 1, { kind: "retry", privateChat: false });
    assert.equal(f.prompts.length, 1);
  } finally { await f.bridge.stop(); }
});

test("unpaired controls pass through the existing pairing gate", async () => {
  const f = await fixture({ private: true });
  try {
    await f.send("/retry", 1);
    assert.equal(f.prompts.length, 0);
    assert.equal(f.forks.length, 0);
  } finally { await f.bridge.stop(); }
});

test("missing fork boundary refuses retry rather than cloning all history", async () => {
  const f = await fixture();
  try {
    await f.send("task", 1); f.history.clear(); await f.send("/retry", 2);
    assert.equal(f.forks.length, 0); assert.equal(f.prompts.length, 1);
  } finally { await f.bridge.stop(); }
});

test("reset makes old message controls stale", async () => {
  const f = await fixture();
  try {
    await f.send("task", 1); await f.send("/reset", 2);
    await f.send("corrected", 1, { kind: "edit" });
    assert.equal(f.forks.length, 0); assert.equal(f.prompts.length, 1);
  } finally { await f.bridge.stop(); }
});

test("message mapping persists, isolates bot identities and bounds retained turns", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "telegram-turns-"));
  const file = path.join(dir, "db.sqlite");
  let store = new BridgeStore(file);
  const turn = { messageId: 1, senderId: "123", text: "x", sessionID: "s", directory: dir,
    userMessageID: "msg_test", controlToken: "a", state: "complete", replayable: true };
  store.saveTelegramTurn("a", "123", turn); store.close(); store = new BridgeStore(file);
  assert.equal(store.getTelegramTurn("a", "123", 1).userMessageID, "msg_test");
  assert.equal(store.getTelegramTurn("b", "123", 1), null);
  for (let n = 2; n <= 102; n++) store.saveTelegramTurn("a", "123", { ...turn, messageId: n });
  assert.equal(store.getTelegramTurn("a", "123", 1), null);
  store.close();
});

function answer(preview, text = "hello") {
  preview.event({ type: "message.updated", properties: { info: { id: "a", sessionID: "s", role: "assistant", parentID: "u" } } });
  preview.event({ type: "message.part.updated", properties: { part: { id: "p", messageID: "a", sessionID: "s", type: "text", text } } });
}
test("preview streams text deltas but never reasoning, user text, child sessions or tool outputs", async () => {
  const sent = [];
  const p = new TelegramPreview(() => "s", () => "u", async text => { sent.push(text); }, 10);
  answer(p);
  p.event({ type: "message.part.delta", properties: { sessionID: "s", messageID: "a", partID: "p", field: "text", delta: " world" } });
  for (const type of ["reasoning", "tool"]) p.event({ type: "message.part.updated", properties: { part: { id: type, messageID: "a", sessionID: "s", type, text: "SECRET" } } });
  p.event({ type: "message.part.updated", properties: { part: { id: "user", messageID: "u", sessionID: "s", type: "text", text: "SECRET" } } });
  p.event({ type: "message.part.updated", properties: { part: { id: "child", messageID: "a", sessionID: "child", type: "text", text: "SECRET" } } });
  await until(() => sent.length); await p.finish();
  assert.deepEqual(sent, ["hello world"]);
});
test("preview waits for in-flight send before finishing and never sends afterward", async () => {
  let release, done = false, calls = 0;
  const p = new TelegramPreview(() => "s", () => "u", async () => { calls++; await new Promise(r => { release = r; }); }, 10);
  answer(p); await until(() => release);
  const finishing = p.finish().then(() => { done = true; });
  await sleep(20); assert.equal(done, false); release(); await finishing;
  answer(p, "late"); await sleep(20); assert.equal(calls, 1);
});
test("draft failure disables previews without failing final delivery", async () => {
  let calls = 0;
  const p = new TelegramPreview(() => "s", () => "u", async () => { calls++; throw new Error("429"); }, 10);
  answer(p); await until(() => calls); answer(p, "next"); await sleep(30); await p.finish();
  assert.equal(calls, 1);
});
test("unknown parent never streams", async () => {
  let calls = 0;
  const p = new TelegramPreview(() => "s", () => undefined, async () => { calls++; }, 10);
  p.event({ type: "message.updated", properties: { info: { id: "a", sessionID: "s", role: "assistant" } } });
  p.event({ type: "message.part.updated", properties: { part: { id: "p", messageID: "a", sessionID: "s", type: "text", text: "private" } } });
  await sleep(25); await p.finish(); assert.equal(calls, 0);
});
test("generated message IDs are unique and OpenCode-compatible", () => {
  const ids = new Set(Array.from({ length: 100 }, () => newUserMessageID()));
  assert.equal(ids.size, 100);
  for (const id of ids) assert.match(id, /^msg_[0-9a-f]{26}$/);
});

test("adapter accepts edits and authenticates versioned private-chat callbacks", async () => {
  let bot; const incoming = [];
  class FakeBot {
    constructor() { bot = this; this.handlers = new Map(); this.api = {}; }
    catch() {} on(name, cb) { this.handlers.set(name, cb); }
  }
  createTelegramAdapter({ id: "bot", token: "fake" }, { groupsEnabled: false }, logger, message => incoming.push(message), undefined, { Bot: FakeBot });
  const msg = { message_id: 1, chat: { id: 123, type: "private" }, from: { id: 123 }, text: "corrected", edit_date: 5 };
  await bot.handlers.get("edited_message")({ editedMessage: msg, me: { id: 999 } });
  assert.equal(incoming[0].telegram.kind, "edit");
  assert.equal(incoming[0].telegram.editDate, 5);
  const query = { data: "sc:retry:1:0123456789abcdef", from: { id: 456 }, message: msg };
  await bot.handlers.get("callback_query:data")({ callbackQuery: query, answerCallbackQuery: async () => {} });
  assert.equal(incoming.length, 1);
  query.from.id = 123;
  await bot.handlers.get("callback_query:data")({ callbackQuery: query, answerCallbackQuery: async () => {} });
  assert.equal(incoming[1].telegram.kind, "retry");
  assert.equal(incoming[1].telegram.controlToken, "0123456789abcdef");
});
