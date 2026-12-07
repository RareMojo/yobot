// Run with `npm test` (Node's built-in test runner; Node strips the types itself).
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  MAX_AGE_MS, MAX_CHARS, MAX_QUEUE, parseSession, serializeSession, sessionKey,
  type SavedSession,
} from "../src/browserSession.ts";

const NOW = 1_800_000_000_000;
const song = (n: number, title = `Song ${n}`) => ({
  title, url: `https://www.youtube.com/watch?v=video${n}`, duration: 200, thumbnail: `https://i.ytimg.com/vi/video${n}/hq.jpg`,
});
const session: SavedSession = {
  current: { song: song(1), speed: 1.25, position: 42.37, entryId: 7 },
  queue: [{ song: song(2), speed: 1 }, { song: song(3), speed: 0.75 }],
};

test("a session survives a save and load", () => {
  const raw = serializeSession(session, NOW);
  const back = parseSession(raw, NOW + 1000);
  assert.deepEqual(back, { ...session, current: { ...session.current!, position: 42.4 } });
});

test("keys are per user and server", () => {
  assert.notEqual(sessionKey("1", "2"), sessionKey("1", "3"));
  assert.notEqual(sessionKey("1", "2"), sessionKey("4", "2"));
});

test("nothing to keep saves nothing", () => {
  assert.equal(serializeSession({ current: null, queue: [] }, NOW), null);
});

test("a queue without a current song is kept", () => {
  const back = parseSession(serializeSession({ current: null, queue: session.queue }, NOW), NOW);
  assert.deepEqual(back, { current: null, queue: session.queue });
});

test("stale, future, garbage and wrong-version data is dropped", () => {
  const raw = serializeSession(session, NOW)!;
  assert.equal(parseSession(raw, NOW + MAX_AGE_MS + 1), null);
  assert.equal(parseSession(raw, NOW - 5 * 60_000), null);  // saved "in the future": clock went wrong
  for (const bad of [null, "", "{", "[]", "null", "42", JSON.stringify({ ...JSON.parse(raw), v: 2 })]) {
    assert.equal(parseSession(bad, NOW), null, String(bad));
  }
});

test("invalid songs are dropped one by one", () => {
  const data = JSON.parse(serializeSession(session, NOW)!);
  data.queue.push(
    { song: { ...song(4), url: "https://evil.example/x" }, speed: 1 },
    { song: song(5), speed: 2 },
    { song: { ...song(6), thumbnail: "javascript:alert(1)" }, speed: 1 },
    { song: { ...song(7), duration: -3 }, speed: 1 },
    "junk",
    { song: { ...song(8), duration: null, thumbnail: null }, speed: 1 },  // a livestream is fine
  );
  const back = parseSession(JSON.stringify(data), NOW)!;
  assert.deepEqual(back.queue.map((q) => q.song.url), [song(2).url, song(3).url, song(8).url]);
});

test("a bad or finished current song is dropped, the queue kept", () => {
  for (const position of [-1, 1e9, "12", null]) {
    const data = JSON.parse(serializeSession(session, NOW)!);
    data.current.position = position;
    const back = parseSession(JSON.stringify(data), NOW)!;
    assert.equal(back.current, null, String(position));
    assert.equal(back.queue.length, 2);
  }
});

test("a bad history entry id only loses the like link", () => {
  const data = JSON.parse(serializeSession(session, NOW)!);
  data.current.entryId = "7";
  assert.equal(parseSession(JSON.stringify(data), NOW)!.current!.entryId, null);
});

test("the queue is capped", () => {
  const long = { current: null, queue: Array.from({ length: MAX_QUEUE + 50 }, (_, i) => ({ song: song(i), speed: 1 })) };
  assert.equal(parseSession(serializeSession(long, NOW), NOW)!.queue.length, MAX_QUEUE);
});

test("huge sessions are trimmed to fit, keeping the current song", () => {
  const big = {
    current: session.current,
    queue: Array.from({ length: MAX_QUEUE }, (_, i) => ({ song: { ...song(i, "x".repeat(500)), thumbnail: "https://i.ytimg.com/" + "x".repeat(900) }, speed: 1 })),
  };
  const raw = serializeSession(big, NOW)!;
  assert.ok(raw.length <= MAX_CHARS);
  const back = parseSession(raw, NOW)!;
  assert.equal(back.current!.song.url, song(1).url);
  assert.ok(back.queue.length > 0 && back.queue.length < MAX_QUEUE);
  assert.equal(parseSession("x".repeat(MAX_CHARS + 1), NOW), null);
});
