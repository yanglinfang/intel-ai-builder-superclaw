import { randomBytes } from "node:crypto";

export type TelegramInput = {
  kind: "message" | "edit" | "stop" | "retry" | "apply-edit";
  messageId: number;
  senderId: string;
  privateChat: boolean;
  controlToken?: string;
  editDate?: number;
};

export type TelegramTurn = {
  messageId: number;
  senderId: string;
  text: string;
  pendingEdit?: string;
  pendingEditToken?: string;
  editDate?: number;
  controlToken: string;
  sessionID: string;
  directory: string;
  userMessageID?: string;
  state: "queued" | "running" | "complete" | "stopped";
  replayable: boolean;
};

let lastTime = 0;
let counter = 0;
/** OpenCode-compatible ascending IDs, assigned before prompt dispatch for edit/fork mapping. */
export function newUserMessageID(): string {
  const now = Date.now();
  counter = now === lastTime ? counter + 1 : 1;
  lastTime = now;
  const time = BigInt.asUintN(48, BigInt(now) * 4096n + BigInt(counter)).toString(16).padStart(12, "0");
  return `msg_${time}${randomBytes(7).toString("hex")}`;
}

export class TelegramRunCancelled extends Error {
  constructor() { super("Telegram run stopped"); }
}
