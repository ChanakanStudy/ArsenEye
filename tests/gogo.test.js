// ทดสอบตัวแปลงแพ็กเก็ต GoGo Board (รันด้วย: node tests/gogo.test.js)
const assert = require("assert");
const G = require("../app/static/js/gogo.js");

let n = 0;
const test = (name, fn) => { fn(); n += 1; console.log("ok -", name); };

test("parse device register (GoGo Board 7)", () => {
  const f = new Uint8Array(63);
  f[0] = 0; f[1] = 0x01; f[2] = 0x10;           // sensor 1 = 272
  f[3] = 0x03; f[4] = 0x3e;                      // sensor 2 = 830
  f[17] = 6; f[19] = 3; f[20] = 2; f[21] = 6; f[60] = 29;
  const r = G.parseReport(f);
  assert.deepStrictEqual(r.sensors, [272, 830, 0, 0]);
  assert.strictEqual(r.board.name, "GoGo Board 7");
  assert.strictEqual(r.board.firmware, "3.2.6");
  assert.strictEqual(r.boardTemperature, 29);
});

test("non-report packets are not parsed as reports", () => {
  const f = new Uint8Array(63); f[0] = 20;
  assert.strictEqual(G.parseReport(f), null);
  assert.strictEqual(G.parseReport(new Uint8Array(10)), null);
});

test("decode framed gmessage [type][len]['key,value']", () => {
  const text = Buffer.from("qc,VALID");
  const f = new Uint8Array(63); f[0] = 31; f[1] = text.length; f.set(text, 2);
  assert.deepStrictEqual(G.decodeMessage(f), { key: "qc", value: "VALID", method: "framed" });
});

test("decode gmessage by scanning when framing differs", () => {
  const f = new Uint8Array(63); f[0] = 40; f[1] = 9; f[2] = 0;
  f.set(Buffer.from("temp,27.4"), 5);
  const m = G.decodeMessage(f);
  assert.strictEqual(m.key, "temp"); assert.strictEqual(m.value, "27.4"); assert.strictEqual(m.method, "scanned");
});

test("report/response/image packets are never messages", () => {
  for (const t of [0, 20, 21]) {
    const f = new Uint8Array(63); f[0] = t; f.set(Buffer.from("a,b"), 2);
    assert.strictEqual(G.decodeMessage(f), null);
  }
});

test("build commands: beep, show text, clock", () => {
  const b = G.commands.beep();
  assert.strictEqual(b.length, 63); assert.strictEqual(b[0], 0); assert.strictEqual(b[1], 11);
  const t = G.commands.showText("READY ด้วย");
  assert.strictEqual(t[1], 60);
  assert.strictEqual(Buffer.from(t.slice(2, 8)).toString(), "READY ");
  assert.strictEqual(t[8], 0);                    // Thai stripped, NUL-terminated
  const c = G.commands.syncClock(new Date(2026, 11, 7, 13, 5, 9));
  assert.deepStrictEqual(Array.from(c.slice(0, 9)), [0, 50, 9, 5, 13, 1, 7, 12, 26]);
});

test("readings convert raw ports with settings", () => {
  const r = { sensors: [272, 830, 0, 0] };
  const v = G.readings(r, Object.assign({}, G.DEFAULT_SETTINGS));
  assert.strictEqual(v.temperature, 27.2); assert.strictEqual(v.cuvettePresent, true);
  const v2 = G.readings(r, Object.assign({}, G.DEFAULT_SETTINGS, { irPresentWhenHigh: false }));
  assert.strictEqual(v2.cuvettePresent, false);
});

test("GoGoLink stores messages and logs unknown packets", () => {
  const link = new G.GoGoLink();
  const got = [];
  link.on("message", (m) => got.push(m));
  const text = Buffer.from("state,CAPTURE");
  const f = new Uint8Array(63); f[0] = 31; f[1] = text.length; f.set(text, 2);
  link.handlePacket(f);
  assert.strictEqual(link.messages.state.value, "CAPTURE");
  assert.strictEqual(got.length, 1);
  assert.strictEqual(link.packetLog[0].type, 31);
});

console.log(`${n} tests passed`);
