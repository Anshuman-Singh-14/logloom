// Run with: node --test js/test/logloom.test.js
const test = require("node:test");
const assert = require("node:assert");
const L = require("../logloom.js");

const make = (levels = "trace", extra = {}) => {
  const sink = L.memorySink();
  return { loom: L.createLoom({ source: "test", levels, sinks: [sink], ...extra }), records: sink.records };
};

test("levels per channel", () => {
  const { loom, records } = make("info,user=off,network=trace");
  loom.channel("app").debug("no");
  loom.channel("user").critical("no");
  loom.channel("network.http").trace("yes");
  assert.deepEqual(records.map((r) => r.event), ["yes"]);
  assert.throws(() => L.parseLevels("loud"));
  assert.throws(() => L.parseLevels("constructor"));
});

test("record shape, bind and trace", () => {
  const { loom, records } = make();
  loom.trace = "abc";
  loom.channel("app", { a: 1 }).bind({ b: 2 }).info("e", { c: 3, msg: "m" });
  const { data, trace, msg, seq, source } = records[0];
  assert.deepEqual({ data, trace, msg, seq, source },
    { data: { a: 1, b: 2, c: 3 }, trace: "abc", msg: "m", seq: 1, source: "test" });
});

test("redaction", () => {
  const { loom, records } = make("trace", { redactor: L.createRedactor({ patterns: [/\d{2}[A-Z]{3}\d{4}/] }) });
  loom.addSecret("V-W6Fu+p%");
  const loop = {}; loop.self = loop;
  loom.channel("app").error("x V-W6Fu+p%", {
    authToken: "t", otp_age_ms: 5, list: ["is V-W6Fu+p%"], id: "99ABC1234", loop, error: new Error("V-W6Fu+p%"),
  });
  const dumped = JSON.stringify(records);
  assert.ok(!dumped.includes("V-W6Fu") && !dumped.includes("99ABC1234"));
  assert.equal(records[0].data.authToken, L.REDACTED);
  assert.equal(records[0].data.otp_age_ms, 5);
});

test("span logs success and failure", async () => {
  const { loom, records } = make();
  const log = loom.channel("app");
  assert.equal(await log.span("work", async (r) => ((r.n = 1), "value")), "value");
  await assert.rejects(log.span("work", async () => { throw new TypeError("x"); }));
  assert.equal(records[1].data.n, 1);
  assert.equal(records[3].error.type, "TypeError");
});

test("batch sink retries, bounds and persists its queue", async () => {
  let online = false, saved = [{ n: "saved" }];
  const sent = [];
  const sink = L.batchSink({
    intervalMs: 1e6, maxBatch: 2, maxQueue: 4,
    send: async (batch) => { if (!online) throw new Error("offline"); sent.push(...batch); },
    store: { load: async () => saved, save: async (queue) => { saved = [...queue]; } },
  });
  for (let n = 0; n < 4; n++) sink.write({ n });
  await sink.flush();
  assert.equal(sink.size, 4);
  assert.deepEqual(saved.map((r) => r.n), [0, 1, 2, 3]);
  online = true;
  await sink.flush();
  assert.deepEqual(sent.map((r) => r.n), [0, 1, 2, 3]);
  assert.deepEqual([sink.size, saved.length], [0, 0]);
});
