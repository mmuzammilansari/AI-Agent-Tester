// Tests for the "Paste cURL" parser (src/lib/curl.ts). Run: npm test  (Node 22.6+)
import assert from "node:assert/strict";
import { parseCurl, shellWords } from "../src/lib/curl.ts";

// Chrome "Copy as cURL (bash)"
const bash = `curl 'https://bot.example.com/api/chat' \\
  -H 'accept: */*' \\
  -H 'accept-language: en-US,en;q=0.9' \\
  -H 'content-type: application/json' \\
  -b 'sessionid=abc123; csrftoken=zz' \\
  -H 'origin: https://bot.example.com' \\
  -H 'priority: u=1, i' \\
  -H 'sec-ch-ua: "Chromium";v="140"' \\
  -H 'sec-fetch-mode: cors' \\
  -H 'user-agent: Mozilla/5.0 (Windows NT 10.0)' \\
  -H 'x-csrftoken: zz' \\
  --data-raw '{"message":"what is the fee?","session_id":"s-9","lang":"en","stream":true}'`;
let r = parseCurl(bash);
assert.equal(r.url, "https://bot.example.com/api/chat");
assert.equal(r.method, "POST");
assert.equal(r.requestField, "message");
assert.equal(r.sessionField, "session_id");
assert.deepEqual(r.extraFields, { lang: "en", stream: true });
const names = r.headers.map((h) => h.name.toLowerCase());
assert.deepEqual(names.slice(0, 2), ["cookie", "x-csrftoken"]);
assert.ok(!names.includes("content-type") && !names.some((n) => n.startsWith("sec-")) && !names.includes("priority"));
assert.equal(r.headers.find((h) => h.name === "Cookie")!.value, "sessionid=abc123; csrftoken=zz");
assert.ok(r.notes.some((n) => n.includes("streamed")));

// Chrome "Copy as cURL (cmd)" on Windows
const cmd = `curl ^"https://bot.example.com/api/chat^" ^
  -H ^"authorization: Bearer eyJhbGciOi.payload.sig^" ^
  -H ^"content-type: application/json^" ^
  --data-raw ^"^{^\\^"input^\\^":^{^\\^"text^\\^":^\\^"hello there^\\^"^},^\\^"model^\\^":^\\^"x^\\^"^}^"`;
r = parseCurl(cmd);
assert.equal(r.url, "https://bot.example.com/api/chat");
assert.equal(r.headers[0].value, "Bearer eyJhbGciOi.payload.sig");
assert.equal(r.requestField, "input.text");
assert.deepEqual(r.extraFields, { input: {}, model: "x" });

// OpenAI-style message list, Firefox style with -X and --data
r = parseCurl(`curl -X POST "https://x.dev/v1/chat" -H "Content-Type: application/json" --data '{"messages":[{"role":"system","content":"s"},{"role":"user","content":"hi"}]}'`);
assert.equal(r.requestField, "messages.1.content");
assert.ok(Array.isArray((r.extraFields as any).messages));
assert.ok(r.notes.some((n) => n.includes("looks public")));

// $'...' ANSI quoting (Chrome uses it when the body has a quote or newline)
assert.deepEqual(shellWords(`curl $'it\\'s\\n' 'a b'`), ["curl", "it's\n", "a b"]);
r = parseCurl(`curl 'https://a.io/c' --data-raw $'{"q":"don\\'t"}'`);
assert.equal(r.requestField, "q");

// GET and bad input
assert.ok(parseCurl("curl https://a.io/page").notes.some((n) => n.includes("GET")));
assert.throws(() => parseCurl("fetch('https://a')"), /cURL/);
assert.throws(() => parseCurl("curl 'https://a"), /quote/);
assert.throws(() => parseCurl("curl -H 'a: b'"), /URL/);
// --header=value form and -u basic auth
r = parseCurl(`curl --url=https://a.io/c --header='X-Tenant: t1' -u me:pw -d '{"prompt":"x"}'`);
assert.equal(r.url, "https://a.io/c");
assert.deepEqual(r.headers.map((h) => h.name), ["Authorization", "X-Tenant"]);
assert.equal(r.requestField, "prompt");
console.log("curl parser: all assertions passed");
// streaming bots get a hint
const sseNotes = parseCurl(`curl 'https://a.io/api/team/chat' -H 'accept: text/event-stream' --data-raw '{"message":"hi","parent_id":null}'`);
assert.equal(sseNotes.requestField, "message");
assert.deepEqual(sseNotes.extraFields, { parent_id: null });
assert.ok(sseNotes.notes.some((n) => n.includes("streams")));
console.log("curl parser: streaming assertions passed");
