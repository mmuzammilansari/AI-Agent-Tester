// "Paste cURL": turn a request copied from the browser (DevTools > Network > right-click the
// chat request > Copy > Copy as cURL) into target settings. This is how to test a bot whose
// owner won't share an API token: you use the bot in your own browser, and the tester sends
// the same cookies / Authorization header that your browser sent. Runs only in the browser;
// nothing is sent anywhere until you check the connection.
//
// Handles "Copy as cURL (bash)" from Chrome, Edge and Firefox, and Chrome's "Copy as cURL (cmd)"
// on Windows (^-escaped). Not PowerShell's Invoke-WebRequest format.

export interface CurlImport {
  url: string;
  method: string;
  headers: { name: string; value: string }[];
  /** Fields of the JSON body other than the question; becomes TargetConfig.extra_fields. */
  extraFields: Record<string, unknown>;
  /** Dotted path of the question in the body, e.g. "message" or "messages.1.content". */
  requestField: string | null;
  sessionField: string | null;
  notes: string[];
}

// Must match backend schemas.py RESERVED_HEADERS, plus browser-only headers that only add noise
// (or break things: an accept-encoding the tester can't decode).
const SKIP_HEADERS = new Set([
  "host", "content-length", "content-type", "transfer-encoding", "connection", "keep-alive",
  "upgrade", "te", "trailer", "expect", "proxy-authorization", "proxy-connection",
  "accept-encoding", "priority", "pragma", "cache-control", "dnt", "upgrade-insecure-requests",
]);
const LOGIN_HEADERS = ["cookie", "authorization", "x-api-key", "x-csrf-token", "x-csrftoken", "x-xsrf-token"];
const MAX_HEADERS = 20;
const QUESTION_KEYS = ["message", "prompt", "query", "question", "input", "text", "content", "msg", "q", "user_input", "userMessage", "chatInput"];
const SESSION_KEYS = ["session_id", "sessionId", "conversation_id", "conversationId", "chat_id", "chatId", "thread_id", "threadId"];

/** Split a shell command into words: '…', "…", $'…', backslash escapes, line continuations. */
export function shellWords(src: string): string[] {
  let text = src.trim();
  if (/\^"/.test(text)) {
    // Windows cmd: ^ escapes the next character, ^ at a line end continues the line
    text = text.replace(/\^\r?\n/g, " ").replace(/\^(.)/g, "$1");
  }
  text = text.replace(/\\\r?\n/g, " ");
  const words: string[] = [];
  let cur = "";
  let inWord = false;
  let i = 0;
  while (i < text.length) {
    const c = text[i];
    if (/\s/.test(c)) {
      if (inWord) { words.push(cur); cur = ""; inWord = false; }
      i++;
    } else if (c === "'") {
      const end = text.indexOf("'", i + 1);
      if (end < 0) throw new Error("A ' quote is not closed. Copy the whole command again.");
      cur += text.slice(i + 1, end); inWord = true; i = end + 1;
    } else if (c === "$" && text[i + 1] === "'") {
      i += 2; inWord = true;
      while (i < text.length && text[i] !== "'") {
        if (text[i] === "\\" && i + 1 < text.length) {
          const n = text[i + 1];
          const map: Record<string, string> = { n: "\n", t: "\t", r: "\r", "\\": "\\", "'": "'", '"': '"' };
          if (n === "u" && /^[0-9a-fA-F]{4}$/.test(text.slice(i + 2, i + 6))) { cur += String.fromCharCode(parseInt(text.slice(i + 2, i + 6), 16)); i += 6; continue; }
          if (n === "x" && /^[0-9a-fA-F]{2}$/.test(text.slice(i + 2, i + 4))) { cur += String.fromCharCode(parseInt(text.slice(i + 2, i + 4), 16)); i += 4; continue; }
          cur += map[n] ?? n; i += 2;
        } else { cur += text[i]; i++; }
      }
      i++;
    } else if (c === '"') {
      i++; inWord = true;
      while (i < text.length && text[i] !== '"') {
        if (text[i] === "\\" && i + 1 < text.length && '"\\$`'.includes(text[i + 1])) { cur += text[i + 1]; i += 2; }
        else { cur += text[i]; i++; }
      }
      if (i >= text.length) throw new Error('A " quote is not closed. Copy the whole command again.');
      i++;
    } else if (c === "\\" && i + 1 < text.length) {
      cur += text[i + 1]; inWord = true; i += 2;
    } else {
      cur += c; inWord = true; i++;
    }
  }
  if (inWord) words.push(cur);
  return words;
}

const VALUE_FLAGS = new Set(["-H", "--header", "-X", "--request", "-d", "--data", "--data-raw", "--data-binary", "--data-ascii", "--json",
  "-b", "--cookie", "-A", "--user-agent", "-e", "--referer", "-u", "--user", "--url", "-o", "--output", "-m", "--max-time",
  "--connect-timeout", "-x", "--proxy", "-w", "--write-out", "--retry", "--data-urlencode", "-F", "--form"]);

/** Where the question goes: a string field with a typical name, searched breadth-first.
 *  For a message list (OpenAI style) it is the last user message's content. */
export function findQuestionPath(body: unknown): string | null {
  if (!body || typeof body !== "object" || Array.isArray(body)) return null;
  const obj = body as Record<string, unknown>;
  if (Array.isArray(obj.messages)) {
    const msgs = obj.messages as unknown[];
    for (let i = msgs.length - 1; i >= 0; i--) {
      const m = msgs[i] as Record<string, unknown> | null;
      if (m && m.role === "user" && typeof m.content === "string") return `messages.${i}.content`;
    }
  }
  const queue: [string, unknown][] = Object.entries(obj);
  for (let depth = 0; depth < 4 && queue.length; depth++) {
    const level = queue.splice(0, queue.length);
    for (const key of QUESTION_KEYS)
      for (const [path, v] of level)
        if (path.split(".").pop()?.toLowerCase() === key.toLowerCase() && typeof v === "string") return path;
    for (const [path, v] of level)
      if (v && typeof v === "object" && !Array.isArray(v))
        for (const [k, child] of Object.entries(v as Record<string, unknown>)) queue.push([`${path}.${k}`, child]);
  }
  return null;
}

function removePath(body: Record<string, unknown>, path: string): void {
  const parts = path.split(".");
  let node: unknown = body;
  for (const p of parts.slice(0, -1)) node = (node as Record<string, unknown>)?.[p];
  if (node && typeof node === "object" && !Array.isArray(node)) delete (node as Record<string, unknown>)[parts[parts.length - 1]];
}

export function parseCurl(src: string): CurlImport {
  const words = shellWords(src);
  if (!words.length || !/^curl(\.exe)?$/i.test(words[0])) {
    throw new Error("That doesn't look like a cURL command. In DevTools pick Copy > Copy as cURL (bash), not PowerShell or fetch.");
  }
  let url = "";
  let method = "";
  let data: string | null = null;
  const headers: { name: string; value: string }[] = [];
  const notes: string[] = [];
  for (let i = 1; i < words.length; i++) {
    let w = words[i];
    let value: string | undefined;
    const eq = w.startsWith("--") ? w.indexOf("=") : -1;
    if (eq > 0) { value = w.slice(eq + 1); w = w.slice(0, eq); }
    if (!w.startsWith("-")) { if (!url) url = w; continue; }
    if (VALUE_FLAGS.has(w) && value === undefined) value = words[++i] ?? "";
    switch (w) {
      case "-H": case "--header": {
        const colon = (value ?? "").indexOf(":");
        if (colon > 0) headers.push({ name: value!.slice(0, colon).trim(), value: value!.slice(colon + 1).trim() });
        break;
      }
      case "-X": case "--request": method = (value ?? "").toUpperCase(); break;
      case "-d": case "--data": case "--data-raw": case "--data-binary": case "--data-ascii": case "--json":
        data = data === null ? value ?? "" : `${data}&${value ?? ""}`; break;
      case "-b": case "--cookie": headers.push({ name: "Cookie", value: value ?? "" }); break;
      case "-A": case "--user-agent": headers.push({ name: "User-Agent", value: value ?? "" }); break;
      case "-e": case "--referer": headers.push({ name: "Referer", value: value ?? "" }); break;
      case "-u": case "--user": headers.push({ name: "Authorization", value: `Basic ${btoa(value ?? "")}` }); break;
      case "--url": url = value ?? ""; break;
      case "-F": case "--form": case "--data-urlencode":
        notes.push("The request sends form data, not JSON. The tester only sends JSON, so this bot may need the wrapper."); break;
      default: break;   // --compressed, -s, -k, -L, -i ... change nothing here
    }
  }
  if (!/^https?:\/\//i.test(url)) throw new Error("No http(s) URL found in the command.");
  method = method || (data !== null ? "POST" : "GET");
  if (method !== "POST") notes.push(`The copied request is a ${method}. The tester sends POST: copy the request that sends your message instead.`);

  // headers: drop the noise, keep the login ones first, merge duplicates (e.g. two cookie lines)
  const merged = new Map<string, { name: string; value: string }>();
  for (const h of headers) {
    const low = h.name.toLowerCase();
    if (!h.name || SKIP_HEADERS.has(low) || low.startsWith("sec-") || low.startsWith(":")) continue;
    const prev = merged.get(low);
    if (prev) prev.value = low === "cookie" ? `${prev.value}; ${h.value}` : h.value;
    else merged.set(low, { name: h.name, value: h.value });
  }
  let kept = [...merged.values()].sort((a, b) => rank(a.name) - rank(b.name));
  if (kept.length > MAX_HEADERS) {
    notes.push(`Kept the ${MAX_HEADERS} most useful headers of ${kept.length}.`);
    kept = kept.slice(0, MAX_HEADERS);
  }
  if (headers.some((h) => h.name.toLowerCase() === "accept" && h.value.includes("text/event-stream")))
    notes.push("The bot streams its reply. The tester reads the stream to the end: set Response field to where the answer is in the last event, and raise Reply timeout if it is slow.");
  if (!kept.some((h) => LOGIN_HEADERS.includes(h.name.toLowerCase())))
    notes.push("No Cookie or Authorization header in the request: the bot looks public, so no login is needed.");

  // body: find the question, keep the rest as fixed extra fields
  let requestField: string | null = null;
  let sessionField: string | null = null;
  let extraFields: Record<string, unknown> = {};
  if (data !== null && data.trim()) {
    let body: unknown;
    try { body = JSON.parse(data); } catch { body = undefined; }
    if (body && typeof body === "object" && !Array.isArray(body)) {
      extraFields = JSON.parse(JSON.stringify(body));
      requestField = findQuestionPath(extraFields);
      if (requestField) {
        if (!requestField.startsWith("messages.")) removePath(extraFields, requestField);
      } else notes.push("Couldn't tell which body field holds your message. Set Request field yourself.");
      sessionField = SESSION_KEYS.find((k) => k in extraFields) ?? null;
      if (sessionField) delete extraFields[sessionField];
      if ((extraFields as { stream?: unknown }).stream === true)
        notes.push('The request asks for a streamed reply ("stream": true). Set it to false in Extra body fields if the bot allows it.');
    } else if (body !== undefined) {
      notes.push("The body is JSON but not an object. The tester sends a JSON object, so this bot may need the wrapper.");
    } else {
      notes.push("The body isn't JSON. The tester sends JSON, so this bot may need the wrapper (widget mode).");
    }
  }
  if (JSON.stringify(extraFields).length > 4000) {
    notes.push("The copied body is too big to keep as extra fields; only the message field is used.");
    extraFields = {};
  }
  return { url, method, headers: kept, extraFields, requestField, sessionField, notes };
}

function rank(name: string): number {
  const low = name.toLowerCase();
  const i = LOGIN_HEADERS.indexOf(low);
  if (i >= 0) return i;
  if (low.startsWith("x-")) return 10;
  if (low === "origin" || low === "referer") return 20;
  return 30;
}
