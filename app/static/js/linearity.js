// ทดสอบความเป็นเส้นตรงของเซนเซอร์แสง: ดัชนีการดูดกลืน A กับความเข้มข้นของสารละลายมาตรฐาน
// A = log10((blank − dark) ÷ (ตัวอย่าง − dark)) แบบเดียวกับค่า A ในระบบ ArsenEye
(function (root) {
  "use strict";

  /** ดัชนีการดูดกลืนจากค่าดิบ คืน null ถ้าคำนวณไม่ได้ (แสงผ่านน้อยกว่าหรือเท่ากับ dark) */
  function absorbance(blank, sample, dark) {
    dark = Number.isFinite(dark) ? dark : 0;
    const b = blank - dark, s = sample - dark;
    if (!Number.isFinite(b) || !Number.isFinite(s) || b <= 0 || s <= 0) return null;
    return Math.log10(b / s);
  }

  /** เส้นตรง y = m·x + b ด้วยกำลังสองน้อยที่สุด พร้อม LOD = 3.3·s/m และ LOQ = 10·s/m (s = ส่วนเบี่ยงเบนของจุดรอบเส้น) */
  function linearFit(points) {
    const p = (points || []).filter((q) => Number.isFinite(q.x) && Number.isFinite(q.y));
    if (p.length < 2) return null;
    const n = p.length;
    const mx = p.reduce((a, q) => a + q.x, 0) / n, my = p.reduce((a, q) => a + q.y, 0) / n;
    const sxx = p.reduce((a, q) => a + (q.x - mx) ** 2, 0);
    if (sxx < 1e-12) return null;                     // ทุกจุดความเข้มข้นเดียวกัน
    const m = p.reduce((a, q) => a + (q.x - mx) * (q.y - my), 0) / sxx;
    const b = my - m * mx;
    const residuals = p.map((q) => q.y - (m * q.x + b));
    const ssRes = residuals.reduce((a, r) => a + r * r, 0);
    const ssTot = p.reduce((a, q) => a + (q.y - my) ** 2, 0);
    const syx = n > 2 ? Math.sqrt(ssRes / (n - 2)) : 0;
    const lod = m !== 0 && n > 2 ? (3.3 * syx) / Math.abs(m) : null;
    const loq = m !== 0 && n > 2 ? (10 * syx) / Math.abs(m) : null;
    return { m, b, n, r2: ssTot > 0 ? 1 - ssRes / ssTot : 1, syx, lod, loq, residuals,
      xMin: Math.min(...p.map((q) => q.x)), xMax: Math.max(...p.map((q) => q.x)) };
  }

  /** รวมจุดที่ความเข้มข้นเท่ากัน (วัดซ้ำ) เป็นค่าเฉลี่ย ± SD */
  function levels(points) {
    const by = new Map();
    (points || []).filter((q) => Number.isFinite(q.x) && Number.isFinite(q.y))
      .forEach((q) => { const k = +q.x.toPrecision(10); (by.get(k) || by.set(k, []).get(k)).push(q.y); });
    return [...by.entries()].sort((a, b) => a[0] - b[0]).map(([x, ys]) => {
      const mean = ys.reduce((a, v) => a + v, 0) / ys.length;
      const sd = ys.length > 1 ? Math.sqrt(ys.reduce((a, v) => a + (v - mean) ** 2, 0) / (ys.length - 1)) : 0;
      return { x, n: ys.length, mean, sd };
    });
  }

  /** เกณฑ์ผ่านการทดสอบ: อย่างน้อย 4 ระดับ (ทีมใช้ 5, 10, 15, 20), R² ≥ 0.99, ทิศทางถูก, ไม่มีจุดหลุดเส้น */
  const MIN_LEVELS = 4, MIN_R2 = 0.99;
  /** จุดที่หลุดเส้น: ตัดจุดนั้นออกแล้วลากเส้นใหม่ ถ้าจุดนั้นห่างเส้นใหม่เกิน 4 เท่าของ s ถือว่าหลุด
   *  (ไม่ใช้ s ของเส้นที่รวมจุดนั้น เพราะจุดที่หลุดดึงทั้งเส้นและ s ไปด้วย) */
  function outliers(points) {
    const p = (points || []).filter((q) => Number.isFinite(q.x) && Number.isFinite(q.y));
    if (p.length < 5) return [];   // น้อยกว่านี้ s ของเส้นที่ตัดจุดออกเชื่อไม่ได้
    // ต้องห่างจริงในทางปฏิบัติด้วย (เกิน 2% ของช่วงค่า) ไม่งั้นข้อมูลที่ดีมากจะโดนตั้งธงเพราะ s เล็กเกินไป
    const ys = p.map((q) => q.y), floor = 0.02 * (Math.max(...ys) - Math.min(...ys));
    return p.map((q, i) => {
      const f = linearFit(p.filter((_, j) => j !== i));
      if (!f || f.syx <= 0) return -1;
      return Math.abs(q.y - (f.m * q.x + f.b)) > Math.max(4 * f.syx, floor) ? i : -1;
    }).filter((i) => i >= 0);
  }

  function verdict(fit, lv, signal, points) {
    const checks = [];
    const nLv = (lv || []).length;
    checks.push({ key: "levels", ok: nLv >= MIN_LEVELS, text: `ความเข้มข้นอย่างน้อย ${MIN_LEVELS} ระดับ (มี ${nLv})` });
    if (!fit) return { pass: false, checks, outliers: [] };
    checks.push({ key: "r2", ok: fit.r2 >= MIN_R2, text: `R² ≥ ${MIN_R2} (ได้ ${fit.r2.toFixed(4)})` });
    // A ต้องเพิ่มเมื่อเข้มข้นขึ้น ส่วนค่าดิบของแสงที่ผ่านควรลดลง
    const wantUp = signal !== "raw";
    checks.push({ key: "slope", ok: wantUp ? fit.m > 0 : fit.m < 0,
      text: wantUp ? "ดัชนี A เพิ่มขึ้นเมื่อเข้มข้นขึ้น" : "แสงที่ผ่านลดลงเมื่อเข้มข้นขึ้น" });
    const out = points ? outliers(points) : [];
    checks.push({ key: "outliers", ok: out.length === 0, text: out.length ? `มี ${out.length} จุดหลุดจากเส้นมาก ควรวัดซ้ำ` : "ไม่มีจุดหลุดจากเส้นมาก" });
    return { pass: checks.every((c) => c.ok), checks, outliers: out };
  }

  const api = { absorbance, linearFit, levels, outliers, verdict, MIN_LEVELS, MIN_R2 };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.Linearity = api;
})(typeof window !== "undefined" ? window : globalThis);
