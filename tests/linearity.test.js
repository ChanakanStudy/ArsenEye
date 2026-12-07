// ทดสอบการคำนวณความเป็นเส้นตรงของเซนเซอร์แสง (รันด้วย: node tests/linearity.test.js)
const assert = require("assert");
const L = require("../app/static/js/linearity.js");

let n = 0;
const test = (name, fn) => { fn(); n += 1; console.log("ok -", name); };
const near = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) < eps, `${a} != ${b}`);

test("absorbance from blank, sample and dark", () => {
  near(L.absorbance(1000, 100), 1);
  near(L.absorbance(1050, 150, 50), 1);              // หัก dark ก่อน
  near(L.absorbance(500, 500), 0);
  assert.strictEqual(L.absorbance(100, 40, 50), null); // แสงผ่านน้อยกว่า dark
  assert.strictEqual(L.absorbance(0, 10), null);
});

test("Beer-Lambert series gives a perfect line", () => {
  // ตัวอย่างที่ตามกฎเบียร์–แลมเบิร์ต: แสงผ่าน = blank × 10^(−k·C)
  const blank = 900, k = 0.05;
  const pts = [0, 2, 4, 6, 8, 10].map((c) => ({ x: c, y: L.absorbance(blank, blank * 10 ** (-k * c)) }));
  const f = L.linearFit(pts);
  near(f.m, k); near(f.b, 0); near(f.r2, 1);
  const v = L.verdict(f, L.levels(pts), "absorbance", pts);
  assert.strictEqual(v.pass, true);
});

test("raw light is not linear but the check knows its direction", () => {
  const blank = 900, k = 0.05;
  const pts = [0, 2, 4, 6, 8, 10].map((c) => ({ x: c, y: blank * 10 ** (-k * c) }));
  const f = L.linearFit(pts);
  assert.ok(f.m < 0);
  const v = L.verdict(f, L.levels(pts), "raw");
  assert.strictEqual(v.checks.find((c) => c.key === "slope").ok, true);
});

test("LOD and LOQ from scatter around the line", () => {
  const pts = [{ x: 0, y: 0.01 }, { x: 1, y: 0.09 }, { x: 2, y: 0.21 }, { x: 3, y: 0.29 }, { x: 4, y: 0.41 }];
  const f = L.linearFit(pts);
  assert.ok(f.syx > 0);
  near(f.lod, (3.3 * f.syx) / f.m); near(f.loq, (10 * f.syx) / f.m);
});

test("replicates are grouped by concentration", () => {
  const lv = L.levels([{ x: 2, y: 0.1 }, { x: 0, y: 0 }, { x: 2, y: 0.3 }]);
  assert.deepStrictEqual(lv.map((l) => [l.x, l.n]), [[0, 1], [2, 2]]);
  near(lv[1].mean, 0.2); near(lv[1].sd, Math.sqrt(0.02));
});

test("too few levels, a bent curve and an outlier fail", () => {
  const few = [{ x: 0, y: 0 }, { x: 1, y: 0.1 }, { x: 2, y: 0.2 }];
  assert.strictEqual(L.verdict(L.linearFit(few), L.levels(few)).pass, false);
  const bent = [0, 1, 2, 3, 4, 5].map((x) => ({ x, y: Math.sqrt(x) }));
  const vb = L.verdict(L.linearFit(bent), L.levels(bent));
  assert.strictEqual(vb.checks.find((c) => c.key === "r2").ok, false);
  const out = [0, 1, 2, 3, 4, 5, 6, 7].map((x) => ({ x, y: 0.1 * x + (x % 2 ? 0.002 : -0.002) }));
  out[4].y += 0.08;
  const vo = L.verdict(L.linearFit(out), L.levels(out), "absorbance", out);
  assert.deepStrictEqual(vo.outliers, [4]);
});

test("no fit without two different concentrations", () => {
  assert.strictEqual(L.linearFit([{ x: 1, y: 2 }]), null);
  assert.strictEqual(L.linearFit([{ x: 1, y: 2 }, { x: 1, y: 3 }]), null);
});

test("the team's four-level series (5, 10, 15, 20) can pass", () => {
  const blank = 820, k = 0.03;
  const pts = [5, 10, 15, 20].map((c) => ({ x: c, y: L.absorbance(blank, blank * 10 ** (-k * c)) }));
  const v = L.verdict(L.linearFit(pts), L.levels(pts), "absorbance", pts);
  assert.strictEqual(v.pass, true);
  assert.strictEqual(v.checks.find((c) => c.key === "levels").ok, true);
});

test("a tiny offset on near-perfect data is not called an outlier", () => {
  const pts = [{ x: 0, y: 0 }, { x: 5, y: 0.147 }, { x: 10, y: 0.290 }, { x: 10, y: 0.291 }, { x: 15, y: 0.432 }, { x: 20, y: 0.574 }];
  assert.deepStrictEqual(L.outliers(pts), []);
});

console.log(`${n} tests passed`);
