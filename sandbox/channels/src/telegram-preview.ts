/** Bounded, answer-only previews. Telegram failures must never fail the agent turn. */
export class TelegramPreview {
  private messageIDs = new Set<string>();
  private parts = new Map<string, { messageID: string; text: string }>();
  private currentMessage = "";
  private pending = Promise.resolve();
  private timer: ReturnType<typeof setInterval>;
  private text = "";
  private sent = "";
  private closed = false;
  private sending = false;
  private unavailable = false;
  constructor(
    private sessionID: () => string,
    private userMessageID: () => string | undefined,
    private send: (text: string) => Promise<void>,
    intervalMs = 1500,
  ) {
    this.timer = setInterval(() => this.flush(), intervalMs);
    this.timer.unref?.();
  }
  event(event: { type: string; properties?: any }) {
    if (this.closed) return;
    const p = event.properties;
    if (!p) return;
    if (event.type === "message.updated") {
      const info = p.info;
      if (info?.role === "assistant" && info.sessionID === this.sessionID() &&
          typeof this.userMessageID() === "string" && info.parentID === this.userMessageID() && typeof info.id === "string") {
        this.messageIDs.add(info.id);
        if (this.messageIDs.size > 64) this.messageIDs.delete(this.messageIDs.values().next().value!);
      }
      return;
    }
    if (event.type === "message.part.updated") {
      const part = p.part;
      if (part?.sessionID !== this.sessionID() || !this.messageIDs.has(part.messageID)) return;
      if (part.type !== "text" || part.ignored || part.synthetic || typeof part.id !== "string" || typeof part.text !== "string") return;
      if (part.messageID !== this.currentMessage) {
        this.parts.clear();
        this.currentMessage = part.messageID;
      }
      this.parts.set(part.id, { messageID: part.messageID, text: Array.from(part.text).slice(0, 4096).join("") });
      if (this.parts.size > 32) this.parts.delete(this.parts.keys().next().value!);
    } else if (event.type === "message.part.delta") {
      if (p.sessionID !== this.sessionID() || p.field !== "text" || typeof p.delta !== "string") return;
      const part = this.parts.get(p.partID);
      if (!part || part.messageID !== p.messageID) return;
      part.text = Array.from(part.text + p.delta).slice(0, 4096).join("");
    } else return;
    // Array.from avoids splitting a UTF-16 surrogate pair at the boundary.
    this.text = Array.from([...this.parts.values()].map(p => p.text).join("\n")).slice(0, 4000).join("");
  }
  private flush() {
    if (this.closed || this.sending || this.unavailable || !this.text || this.text === this.sent) return;
    const text = this.text;
    this.sending = true;
    this.pending = this.send(text).then(() => { this.sent = text; }).catch(() => {
      // Avoid retry storms (including 429s). The normal final reply still delivers.
      this.unavailable = true;
    }).finally(() => { this.sending = false; });
  }
  async finish() {
    this.closed = true;
    clearInterval(this.timer);
    await this.pending; // No late draft may land after the persistent final answer.
  }
}
