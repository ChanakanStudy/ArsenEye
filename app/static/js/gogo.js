/* GoGo Board ↔ ArsenEye ผ่าน WebHID (Chrome / Edge เท่านั้น)
 *
 * เขียนขึ้นใหม่จากเอกสารโปรโตคอลที่ LILCMU เผยแพร่ไว้ที่
 * https://github.com/LILCMU/gogo-api-demo/blob/master/docs/protocol.md
 * (ไม่ได้คัดลอกโค้ดจาก repo นั้น เพราะ repo ไม่มี license)
 *
 * สิ่งที่ยืนยันจากเอกสาร:
 *   - USB VID 0x0461, PID 0x0020, raw HID interface (มี collections), report ID 0, 63 ไบต์ทั้งสองทาง
 *   - บอร์ด → เว็บ: แพ็กเก็ตชนิด 0 (device register) ส่งมาเองประมาณ 20 ครั้งต่อวินาที
 *       ไบต์ 1–8 = เซนเซอร์พอร์ต 1–4 (16 บิต big-endian), 17 = ชนิดบอร์ด, 19–21 = เฟิร์มแวร์,
 *       36–42 = นาฬิกา, 60 = อุณหภูมิในตัวบอร์ด (°C, เฉพาะรุ่น 7)
 *   - เว็บ → บอร์ด: [category, command, params...] เช่น 0/11 = beep, 0/60 = แสดงข้อความบนจอ
 *
 * สิ่งที่ยังไม่ยืนยัน (ต้องลองกับบอร์ดจริง):
 *   - รูปแบบแพ็กเก็ตของคำสั่ง Logo `sendgmessage "key" value` เมื่อส่งออกทาง USB
 *     ไฟล์นี้เดาจากรูปแบบที่บอร์ดใช้คุยกับ Arduino ([ชนิด][ความยาว]["key,value"])
 *     และเก็บแพ็กเก็ตที่ไม่รู้จักทุกอันไว้ในบันทึก เพื่อให้ตรวจรูปแบบจริงได้
 */
(function (root) {
  "use strict";

  const VENDOR_ID = 0x0461;
  const PRODUCT_ID = 0x0020;
  const FRAME_SIZE = 63;
  const PACKET = { REPORT: 0, RESPONSE: 20, IMAGE: 21 };
  const BOARD_TYPES = {
    0: "ไม่มีบอร์ด", 1: "GoGo Board 4", 2: "Pi Topping", 3: "Wireless GoGo",
    4: "GoGo Board 6", 5: "GoGo Bright", 6: "GoGo Board 7",
  };

  const u16 = (b, i) => (b[i] << 8) | b[i + 1];

  /** แปลงแพ็กเก็ตชนิด 0 (device register) เป็นอ็อบเจกต์ */
  function parseReport(bytes) {
    if (!bytes || bytes.length < FRAME_SIZE || bytes[0] !== PACKET.REPORT) return null;
    const type = bytes[17];
    const is7 = type === 6;
    return {
      sensors: [0, 1, 2, 3].map((i) => u16(bytes, 1 + i * 2)),
      board: {
        type,
        name: BOARD_TYPES[type] || "บอร์ดไม่ทราบรุ่น",
        // รุ่น 7: ไบต์ 19–21 คือเวอร์ชันเฟิร์มแวร์ major.minor.patch
        firmware: is7 ? [bytes[19], bytes[20], bytes[21]].join(".") : `${u16(bytes, 19)} / ${bytes[21]}`,
      },
      clock: { s: bytes[36], m: bytes[37], h: bytes[38], day: bytes[40], month: bytes[41], year: bytes[42] },
      // อุณหภูมิในตัวบอร์ด (อากาศรอบบอร์ด ไม่ใช่น้ำ) มีเฉพาะรุ่น 7
      boardTemperature: is7 ? bytes[60] : null,
      messaging: bytes[45],
    };
  }

  const isPrintable = (c) => c >= 0x20 && c < 0x7f;
  const decodeText = (arr) => {
    try { return new TextDecoder("utf-8", { fatal: false }).decode(Uint8Array.from(arr)); }
    catch (e) { return String.fromCharCode.apply(null, arr); }
  };

  /** พยายามอ่านข้อความ sendgmessage จากแพ็กเก็ตที่ไม่ใช่ชนิด 0/20/21
   *  คืนค่า { key, value, method } หรือ null */
  function decodeMessage(bytes) {
    if (!bytes || bytes.length < 3) return null;
    if ([PACKET.REPORT, PACKET.RESPONSE, PACKET.IMAGE].includes(bytes[0])) return null;
    const split = (text, method) => {
      const clean = text.replace(/\0+$/, "").trim();
      const at = clean.indexOf(",");
      if (at <= 0) return null;
      const key = clean.slice(0, at).trim();
      if (!/^[A-Za-z_][A-Za-z0-9_.-]*$/.test(key)) return null;
      return { key, value: clean.slice(at + 1).trim(), method };
    };
    // แบบที่ 1: [ชนิด][ความยาว]["key,value"] (รูปแบบเดียวกับที่บอร์ดส่งให้ Arduino)
    const len = bytes[1];
    if (len > 0 && 2 + len <= bytes.length) {
      const body = Array.from(bytes.slice(2, 2 + len));
      if (body.every((c) => isPrintable(c) || c === 0 || c >= 0x80)) {
        const r = split(decodeText(body), "framed");
        if (r) return r;
      }
    }
    // แบบที่ 2: หาช่วงตัวอักษรที่อ่านได้ยาวที่สุดที่มีจุลภาค
    let best = "", cur = [];
    for (let i = 1; i <= bytes.length; i++) {
      const c = bytes[i];
      if (i < bytes.length && (isPrintable(c) || c >= 0x80)) { cur.push(c); continue; }
      const t = decodeText(cur);
      if (t.includes(",") && t.length > best.length) best = t;
      cur = [];
    }
    return best ? split(best, "scanned") : null;
  }

  /** สร้างแพ็กเก็ตคำสั่ง 63 ไบต์: [category, command, params...] */
  function buildCommand(category, command, params) {
    params = params || [];
    if (params.length > FRAME_SIZE - 2) throw new RangeError("พารามิเตอร์ยาวเกิน 61 ไบต์");
    const out = new Uint8Array(FRAME_SIZE);
    out[0] = category; out[1] = command;
    params.forEach((v, i) => { out[2 + i] = v & 0xff; });
    return out;
  }
  const commands = {
    beep: () => buildCommand(0, 11),
    // จอบอร์ดแสดงได้เฉพาะตัวอักษรอังกฤษ ตัดที่ 60 ตัวและปิดท้ายด้วย NUL
    showText: (text) => {
      const ascii = Array.from(String(text)).map((ch) => ch.charCodeAt(0)).filter((c) => c >= 0x20 && c < 0x7f).slice(0, 60);
      return buildCommand(0, 60, ascii.concat([0]));
    },
    syncClock: (d) => {
      d = d || new Date();
      return buildCommand(0, 50, [d.getSeconds(), d.getMinutes(), d.getHours(), d.getDay(), d.getDate(), d.getMonth() + 1, d.getFullYear() - 2000]);
    },
  };

  const hex = (bytes, n) => Array.from(bytes.slice(0, n || bytes.length)).map((b) => b.toString(16).padStart(2, "0")).join(" ");

  /** การเชื่อมต่อกับบอร์ดหนึ่งตัว พร้อมระบบ event: connect, disconnect, report, message, packet, error */
  class GoGoLink {
    constructor() {
      this.device = null;
      this.simulating = false;
      this.lastReport = null;
      this.messages = {};          // ค่าล่าสุดของแต่ละ key จาก sendgmessage
      this.packetLog = [];         // แพ็กเก็ตที่ไม่ใช่ชนิด 0 (ไว้ตรวจรูปแบบ)
      this._handlers = {};
      this._sim = null;
      if (GoGoLink.supported()) {
        navigator.hid.addEventListener("connect", ({ device }) => {
          if (!this.connected && GoGoLink.isGoGo(device)) this._open(device).catch((e) => this._emit("error", e));
        });
        navigator.hid.addEventListener("disconnect", ({ device }) => {
          if (device === this.device) this._teardown();
        });
      }
    }

    static supported() { return typeof navigator !== "undefined" && !!navigator.hid; }
    static isGoGo(d) { return d.vendorId === VENDOR_ID && d.productId === PRODUCT_ID && d.collections && d.collections.length > 0; }

    get connected() { return this.simulating || (!!this.device && this.device.opened); }

    on(ev, fn) { (this._handlers[ev] = this._handlers[ev] || []).push(fn); return this; }
    _emit(ev, data) { (this._handlers[ev] || []).forEach((fn) => { try { fn(data); } catch (e) { console.error(e); } }); }

    /** prompt=false: เชื่อมเฉพาะบอร์ดที่เคยอนุญาตแล้ว (ไม่ขึ้นหน้าต่างเลือก) ใช้ตอนเปิดหน้า */
    async connect(prompt) {
      if (!GoGoLink.supported()) throw new Error("เบราว์เซอร์นี้ไม่รองรับ WebHID กรุณาใช้ Chrome หรือ Edge");
      let devices = await navigator.hid.getDevices();
      if (!devices.some(GoGoLink.isGoGo) && prompt) {
        devices = await navigator.hid.requestDevice({ filters: [{ vendorId: VENDOR_ID, productId: PRODUCT_ID }] });
      }
      const dev = devices.find(GoGoLink.isGoGo);
      if (!dev) {
        if (devices.some((d) => d.vendorId === VENDOR_ID && d.productId === PRODUCT_ID)) {
          throw new Error("พบ GoGo Board แต่ไม่พบช่องสื่อสารแบบ raw HID ลองถอดสาย USB แล้วเสียบใหม่");
        }
        return null;
      }
      await this._open(dev);
      return dev;
    }

    async disconnect() {
      if (this.simulating) { this.stopSimulation(); return; }
      if (this.device && this.device.opened) await this.device.close();
      this._teardown();
    }

    async send(frame) {
      if (this.simulating) { this._emit("sent", frame); return; }
      if (!this.device || !this.device.opened) throw new Error("ยังไม่ได้เชื่อมต่อ GoGo Board");
      await this.device.sendReport(0, frame);
      this._emit("sent", frame);
    }

    /** ป้อนแพ็กเก็ตขาเข้า (ใช้ทั้งจากบอร์ดจริงและโหมดจำลอง) */
    handlePacket(bytes) {
      if (bytes[0] === PACKET.REPORT) {
        const r = parseReport(bytes);
        if (r) { this.lastReport = r; this._emit("report", r); }
        return;
      }
      const msg = decodeMessage(bytes);
      const entry = { at: Date.now(), type: bytes[0], hex: hex(bytes, 40), message: msg };
      this.packetLog.unshift(entry);
      this.packetLog.length = Math.min(this.packetLog.length, 50);
      this._emit("packet", entry);
      if (msg) {
        this.messages[msg.key] = { value: msg.value, at: entry.at, method: msg.method };
        this._emit("message", msg);
      }
    }

    async _open(device) {
      if (this.simulating) this.stopSimulation();
      this.device = device;
      if (!device.opened) await device.open();
      device.oninputreport = (e) => {
        this.handlePacket(new Uint8Array(e.data.buffer, e.data.byteOffset, e.data.byteLength).slice());
      };
      this._emit("connect", { name: device.productName || "GoGo Board", simulated: false });
    }

    _teardown() {
      if (this.device) this.device.oninputreport = null;
      this.device = null;
      this.lastReport = null;
      this._emit("disconnect");
    }

    /** โหมดจำลอง: สำหรับสาธิตหรือทดสอบหน้าเว็บโดยไม่มีบอร์ด (ข้อมูลสมมติ) */
    simulate() {
      if (this.device) return;
      this.simulating = true;
      this._emit("connect", { name: "บอร์ดจำลอง (ข้อมูลสมมติ)", simulated: true });
      let t = 0;
      const states = ["WAIT", "PRECHECK", "REACTION", "BASELINE", "CAPTURE", "CALCULATE", "REPORT"];
      const frame = new Uint8Array(FRAME_SIZE);
      const put16 = (i, v) => { frame[i] = (v >> 8) & 0xff; frame[i + 1] = v & 0xff; };
      const sendMsg = (key, value) => {
        const text = Array.from(new TextEncoder().encode(`${key},${value}`));
        const p = new Uint8Array(FRAME_SIZE); p[0] = 31; p[1] = text.length; p.set(text, 2);
        this.handlePacket(p);
      };
      this._sim = setInterval(() => {
        t += 1;
        frame.fill(0);
        put16(1, Math.round(272 + 6 * Math.sin(t / 40)));      // พอร์ต 1: เซนเซอร์อุณหภูมิ (ค่าดิบ)
        put16(3, t % 300 < 260 ? 830 : 120);                    // พอร์ต 2: IR (สูง = มีแท่น)
        frame[17] = 6; frame[19] = 3; frame[20] = 2; frame[21] = 6; frame[60] = 29;
        this.handlePacket(frame.slice());
        if (t % 20 === 0) {
          const st = states[Math.floor(t / 20) % states.length];
          sendMsg("state", st);
          if (st === "REPORT") { sendMsg("temp", (27 + Math.sin(t / 40)).toFixed(1)); sendMsg("qc", "VALID"); }
        }
      }, 50);
    }

    stopSimulation() {
      clearInterval(this._sim); this._sim = null;
      this.simulating = false; this.lastReport = null;
      this._emit("disconnect");
    }
  }

  // ---------------------------------------------------------------- ตั้งค่าพอร์ต (เก็บในเบราว์เซอร์นี้)
  const SETTINGS_KEY = "ae-gogo-settings";
  const DEFAULT_SETTINGS = {
    tempPort: 1, tempScale: 0.1, tempOffset: 0,   // อุณหภูมิ °C = ค่าดิบ × scale + offset (ต้องสอบเทียบกับเทอร์โมมิเตอร์)
    irPort: 2, irThreshold: 500, irPresentWhenHigh: true,
  };
  function loadSettings() {
    try { return Object.assign({}, DEFAULT_SETTINGS, JSON.parse(localStorage.getItem(SETTINGS_KEY) || "{}")); }
    catch (e) { return Object.assign({}, DEFAULT_SETTINGS); }
  }
  function saveSettings(s) { try { localStorage.setItem(SETTINGS_KEY, JSON.stringify(s)); } catch (e) { /* ไม่เป็นไร */ } }

  /** แปลงรายงานดิบเป็นค่าที่ ArsenEye ใช้ (อุณหภูมิน้ำ, มีแท่นหรือไม่) */
  function readings(report, s) {
    if (!report) return null;
    s = s || loadSettings();
    const raw = (p) => (p >= 1 && p <= 4 ? report.sensors[p - 1] : null);
    const tRaw = raw(Number(s.tempPort));
    const irRaw = raw(Number(s.irPort));
    return {
      tempRaw: tRaw,
      temperature: tRaw == null ? null : Math.round((tRaw * Number(s.tempScale) + Number(s.tempOffset)) * 10) / 10,
      irRaw,
      cuvettePresent: irRaw == null ? null : (s.irPresentWhenHigh ? irRaw >= s.irThreshold : irRaw <= s.irThreshold),
    };
  }

  const api = { VENDOR_ID, PRODUCT_ID, FRAME_SIZE, PACKET, parseReport, decodeMessage, buildCommand, commands, hex,
    GoGoLink, loadSettings, saveSettings, readings, DEFAULT_SETTINGS };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.GoGo = api;
  // ใช้การเชื่อมต่อเดียวร่วมกันทั้งหน้า
  if (typeof window !== "undefined") root.gogo = new GoGoLink();
})(typeof window !== "undefined" ? window : globalThis);
