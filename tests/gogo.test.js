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

test("default light output is the Outputs (motor) port 1", () => {
  assert.strictEqual(G.DEFAULT_SETTINGS.lightOutput, "motor");
  assert.deepStrictEqual(G.DEFAULT_SETTINGS.lightPorts, [1]);
  assert.deepStrictEqual(Array.from(G.commands.motorDirection(3, false).slice(0, 4)), [0, 3, 0b100, 0]);
});

test("light commands use a port bitmask and 0-100 power", () => {
  const r = G.commands.relayPower(3, 80);
  assert.deepStrictEqual(Array.from(r.slice(0, 5)), [0, 19, 0b100, 0, 80]);
  assert.deepStrictEqual(Array.from(G.commands.relayPower(1, 150).slice(2, 5)), [1, 0, 100]);   // clamped
  assert.deepStrictEqual(Array.from(G.commands.motorOnOff(2, true).slice(0, 4)), [0, 2, 0b10, 1]);
  assert.deepStrictEqual(Array.from(G.commands.motorPower(4, 60).slice(0, 5)), [0, 6, 0b1000, 0, 60]);
});

test("light state is read back from relay / motor registers", () => {
  const f = new Uint8Array(63); f[17] = 6;
  f[29] = 0; f[30] = 75;                     // relay 2 at 75 %
  f[23] = 0b0001; f[25] = 255;               // motor A on, full PWM
  const rep = G.parseReport(f);
  assert.deepStrictEqual((({ on, pct }) => ({ on, pct }))(G.lightState(rep, { lightOutput: "relay", lightPort: 2 })), { on: true, pct: 75 });
  assert.deepStrictEqual((({ on, pct }) => ({ on, pct }))(G.lightState(rep, { lightOutput: "relay", lightPort: 1 })), { on: false, pct: 0 });
  assert.deepStrictEqual((({ on, pct }) => ({ on, pct }))(G.lightState(rep, { lightOutput: "motor", lightPort: 1 })), { on: true, pct: 100 });
});

test("setLight sends relay or motor frames", async () => {
  const link = new G.GoGoLink(); const sent = [];
  link.simulating = true; link.on("sent", (f) => sent.push(Array.from(f.slice(0, 5))));
  await link.setLight(true, { lightOutput: "relay", lightPort: 1, lightLevel: 90 });
  await link.setLight(false, { lightOutput: "relay", lightPort: 1, lightLevel: 90 });
  await link.setLight(true, { lightOutput: "motor", lightPort: 2, lightLevel: 50 });
  await link.setLight(true, { lightOutput: "motor", lightPort: 1, lightLevel: 100, lightReverse: true });
  await link.setLight(false, { lightOutput: "motor", lightPort: 1, lightLevel: 100 });
  assert.deepStrictEqual(sent, [
    [0, 19, 1, 0, 90], [0, 19, 1, 0, 0],                       // relay on, off
    [0, 3, 2, 1, 0], [0, 6, 2, 0, 50], [0, 2, 2, 1, 0],        // output2: direction CW, power, on
    [0, 3, 1, 0, 0], [0, 6, 1, 0, 100], [0, 2, 1, 1, 0],       // output1 reversed polarity
    [0, 2, 1, 0, 0],                                           // output1 off
  ]);
});

test("summarize raw samples", () => {
  const s = G.summarize([10, 12, 14, NaN]);
  assert.strictEqual(s.n, 3); assert.strictEqual(s.mean, 12); assert.strictEqual(s.sd, 2);
  assert.strictEqual(s.min, 10); assert.strictEqual(s.max, 14);
  assert.strictEqual(G.summarize([]), null);
});

test("fit temperature line from reference points", () => {
  // เซนเซอร์สมมติ: °C = raw × 0.08 + 3 (ค่าดิบลดลงเมื่อร้อนก็ต้องได้ความชันติดลบ)
  const pts = [100, 250, 400].map((raw) => ({ raw, ref: raw * 0.08 + 3 }));
  const f = G.fitTemperature(pts);
  assert.ok(Math.abs(f.scale - 0.08) < 1e-9 && Math.abs(f.offset - 3) < 1e-9);
  assert.ok(f.maxResidual < 1e-9 && f.r2 > 0.999999);
  const ntc = G.fitTemperature([{ raw: 700, ref: 10 }, { raw: 500, ref: 30 }]);
  assert.ok(ntc.scale < 0);
  assert.strictEqual(G.fitTemperature([{ raw: 300, ref: 20 }]), null);
  assert.strictEqual(G.fitTemperature([{ raw: 300, ref: 20 }, { raw: 300, ref: 40 }]), null);
  const bent = G.fitTemperature([{ raw: 100, ref: 10 }, { raw: 200, ref: 25 }, { raw: 300, ref: 30 }]);
  assert.ok(bent.maxResidual > 1);
});

test("IR threshold from empty and present readings", () => {
  const empty = { mean: 120, sd: 3, min: 112, max: 128 }, present = { mean: 830, sd: 4, min: 820, max: 840 };
  assert.deepStrictEqual(G.irThresholdFrom(empty, present), { threshold: 474, presentWhenHigh: true, gap: 710, overlap: false, ok: true });
  const inv = G.irThresholdFrom(present, empty);
  assert.strictEqual(inv.presentWhenHigh, false); assert.strictEqual(inv.threshold, 474);
  const close = G.irThresholdFrom({ mean: 500, sd: 10, min: 480, max: 520 }, { mean: 510, sd: 10, min: 490, max: 530 });
  assert.strictEqual(close.overlap, true); assert.strictEqual(close.ok, false);
});

test("readings flag whether temperature is calibrated", () => {
  const f = new Uint8Array(63); f[1] = 0; f[2] = 126;
  const r = G.parseReport(f);
  assert.strictEqual(G.readings(r, { ...G.DEFAULT_SETTINGS }).tempCalibrated, false);
  const v = G.readings(r, { ...G.DEFAULT_SETTINGS, tempScale: 0.2, tempOffset: 1, tempCal: { at: 1 } });
  assert.strictEqual(v.temperature, 26.2); assert.strictEqual(v.tempCalibrated, true);
});

test("light reading relative to each trial's own start", () => {
  // ทุกครั้งลดลงครึ่งหนึ่งจากจุดเริ่มของตัวเอง แม้จุดเริ่มต่างกัน ผลสัมพัทธ์ต้องเท่ากัน
  for (const start of [100, 50, 200]) {
    const r = G.relativeTo(start, start / 2);
    assert.strictEqual(r.delta, -start / 2); assert.strictEqual(r.pct, 50);
    assert.ok(Math.abs(r.absorb - Math.log10(2)) < 1e-12);
  }
  assert.strictEqual(G.relativeTo(0, 10).pct, null);
  assert.strictEqual(G.relativeTo(100, 0).absorb, null);
  assert.strictEqual(G.relativeTo(null, 10), null);
});

test("two light outputs switch together", async () => {
  const link = new G.GoGoLink(); const sent = [];
  link.simulating = true; link.on("sent", (f) => sent.push(Array.from(f.slice(0, 5))));
  const s = { lightOutput: "motor", lightPorts: [4, 3], lightLevel: 80, lightReverse: true };
  await link.setLight(true, s);
  await link.setLight(false, s);
  assert.deepStrictEqual(sent, [
    [0, 3, 4, 0, 0], [0, 6, 4, 0, 80], [0, 3, 8, 0, 0], [0, 6, 8, 0, 80],   // output3, output4: ทิศทาง + กำลัง
    [0, 2, 4, 1, 0], [0, 2, 8, 1, 0],                                      // แล้วเปิดพร้อมกัน
    [0, 2, 4, 0, 0], [0, 2, 8, 0, 0],                                      // ปิดทั้งสองช่อง
  ]);
  assert.strictEqual(G.lightPortNames(s), "output3 + output4");
});

test("light state across several outputs", () => {
  const f = new Uint8Array(63);
  f[23] = 0b0100; f[27] = 191;                    // เปิดแค่ output3 ที่ 75%
  const rep = G.parseReport(f);
  const s = { lightOutput: "motor", lightPorts: [3, 4] };
  let st = G.lightState(rep, s);
  assert.strictEqual(st.on, false); assert.strictEqual(st.partial, true); assert.strictEqual(st.pct, 75);
  f[23] = 0b1100; f[28] = 191;
  st = G.lightState(G.parseReport(f), s);
  assert.strictEqual(st.on, true); assert.strictEqual(st.partial, false);
  assert.deepStrictEqual(st.ports.map((p) => p.port), [3, 4]);
});

test("old single-port setting still works", () => {
  assert.deepStrictEqual(G.lightPortsOf({ lightPort: 3 }), [3]);
  assert.deepStrictEqual(G.lightPortsOf({ lightPorts: [4, 4, 9, 2] }), [2, 4]);
  assert.deepStrictEqual(G.lightPortsOf({ lightPorts: [] }), [1]);
});

console.log(`${n} tests passed`);
