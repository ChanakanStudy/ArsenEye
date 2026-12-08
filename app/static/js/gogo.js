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
      // สถานะเอาต์พุต: รีเลย์ 29–32 เป็น % (0–100), มอเตอร์ 25–28 เป็น PWM (0–255), 23 = บิตเปิด/ปิดมอเตอร์
      relays: { power: [bytes[29], bytes[30], bytes[31], bytes[32]], status: bytes[35] },
      motors: { onOff: bytes[23], power: [bytes[25], bytes[26], bytes[27], bytes[28]] },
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
    // พอร์ตส่งเป็นบิตมาสก์ (พอร์ต 1 = บิต 0) ตามโปรโตคอลรุ่น 7
    relayPower: (port, pct) => {
      const p = Math.max(0, Math.min(100, Math.round(pct)));
      return buildCommand(0, 19, [1 << (port - 1), p >> 8, p & 0xff]);
    },
    motorPower: (port, pct) => {
      const p = Math.max(0, Math.min(100, Math.round(pct)));
      return buildCommand(0, 6, [1 << (port - 1), p >> 8, p & 0xff]);
    },
    motorOnOff: (port, on) => buildCommand(0, 2, [1 << (port - 1), on ? 1 : 0]),
    // ทิศทางของช่อง Output: 1 = ตามเข็ม (thisway), 0 = ทวนเข็ม (thatway) ใช้สลับขั้วไฟ
    motorDirection: (port, cw) => buildCommand(0, 3, [1 << (port - 1), cw ? 1 : 0]),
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
      this.stats = { total: 0, reports: 0, badReports: 0, lastLen: 0, lastHead: "", lastAt: 0, lastReportId: null, lengths: {} };
      this.sentCount = 0;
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
    off(ev, fn) { this._handlers[ev] = (this._handlers[ev] || []).filter((h) => h !== fn); return this; }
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
      if (this.simulating) { this._simApply(frame); this._emit("sent", frame); return; }
      if (!this.device || !this.device.opened) throw new Error("ยังไม่ได้เชื่อมต่อ GoGo Board");
      await this.device.sendReport(0, frame);
      this.sentCount += 1;
      this._emit("sent", frame);
    }

    /** ป้อนแพ็กเก็ตขาเข้า (ใช้ทั้งจากบอร์ดจริงและโหมดจำลอง) */
    handlePacket(bytes, reportId) {
      // สถิติไว้ตรวจปัญหา: นับทุกแพ็กเก็ตที่เข้ามา ไม่ว่าอ่านได้หรือไม่
      const st = this.stats;
      st.total += 1; st.lastLen = bytes.length; st.lastHead = hex(bytes, 8); st.lastAt = Date.now();
      st.lastReportId = reportId == null ? null : reportId;
      st.lengths[bytes.length] = (st.lengths[bytes.length] || 0) + 1;
      if (bytes[0] === PACKET.REPORT) {
        const r = parseReport(bytes);
        if (r) { st.reports += 1; this.lastReport = r; this._emit("report", r); return; }
        // ชนิด 0 แต่รูปแบบไม่ตรงเอกสาร: ไม่ทิ้งเงียบ บันทึกไว้ให้เห็น
        st.badReports += 1;
        const entry = { at: Date.now(), type: 0, hex: hex(bytes, 40), message: null, note: `ชนิด 0 แต่อ่านไม่ได้ (ยาว ${bytes.length} ไบต์)` };
        if (st.badReports <= 20 || st.badReports % 50 === 0) {
          this.packetLog.unshift(entry); this.packetLog.length = Math.min(this.packetLog.length, 50);
          this._emit("packet", entry);
        }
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
        this.handlePacket(new Uint8Array(e.data.buffer, e.data.byteOffset, e.data.byteLength).slice(), e.reportId);
      };
      this.deviceInfo = {
        name: device.productName || "GoGo Board",
        collections: (device.collections || []).map((c) => ({
          usagePage: "0x" + (c.usagePage || 0).toString(16), usage: "0x" + (c.usage || 0).toString(16),
          inputReports: (c.inputReports || []).map((r) => r.reportId),
          outputReports: (c.outputReports || []).map((r) => r.reportId),
        })),
      };
      this._emit("connect", { name: this.deviceInfo.name, simulated: false });
    }

    _teardown() {
      if (this.device) this.device.oninputreport = null;
      this.device = null;
      this.lastReport = null;
      this._emit("disconnect");
    }

    /** เปิด/ปิดไฟ LED ในกล่องควบคุมแสง ตามพอร์ตที่ตั้งค่าไว้ */
    async setLight(on, s) {
      s = s || loadSettings();
      const ports = lightPortsOf(s), level = on ? Number(s.lightLevel) : 0;
      // หลายช่องพร้อมกัน: ตั้งทิศทางและกำลังทุกช่องก่อน แล้วค่อยเปิดทุกช่อง ไฟจึงติดพร้อมกัน
      if (s.lightOutput === "motor") {
        if (on) {
          for (const port of ports) {
            await this.send(commands.motorDirection(port, !s.lightReverse));
            await this.send(commands.motorPower(port, level));
          }
        }
        for (const port of ports) await this.send(commands.motorOnOff(port, on));
      } else {
        for (const port of ports) await this.send(commands.relayPower(port, level));
      }
      this._emit("light", { on, level, ports });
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
        const ss = this._simState;
        if (ss) { ss.relay.forEach((v, i) => { frame[29 + i] = v; }); frame[35] = ss.relay.reduce((m, v, i) => m | (v > 0 ? 1 << i : 0), 0);
          frame[23] = ss.motorOn; ss.motor.forEach((v, i) => { frame[25 + i] = v; }); }
        this.handlePacket(frame.slice());
        if (t % 20 === 0) {
          const st = states[Math.floor(t / 20) % states.length];
          sendMsg("state", st);
          if (st === "REPORT") { sendMsg("temp", (27 + Math.sin(t / 40)).toFixed(1)); sendMsg("qc", "VALID"); }
        }
      }, 50);
    }

    _simApply(f) {
      const s = this._simState || (this._simState = { relay: [0, 0, 0, 0], motorOn: 0, motor: [0, 0, 0, 0] });
      const idx = Math.log2(f[2] || 1) | 0, val = (f[3] << 8) | f[4];
      if (f[0] !== 0) return;
      if (f[1] === 19) s.relay[idx] = val;
      if (f[1] === 6) s.motor[idx] = Math.round(val * 255 / 100);
      if (f[1] === 2) s.motorOn = f[3] ? (s.motorOn | f[2]) : (s.motorOn & ~f[2]);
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
    lightSensorPort: 3,                            // เซนเซอร์วัดความเข้มแสง (ค่าดิบ) สำหรับการวัดแบบเทียบจุดเริ่มต้น
    // ไฟ LED ในกล่อง: ต่อผ่านวงจรขับ LED ที่ช่อง Outputs (output1–4 = พอร์ตมอเตอร์) หรือช่อง Relays
    // lightPorts: ช่องที่ต่อไฟ เปิดได้หลายช่องพร้อมกันเพื่อให้สว่างพอ
    lightOutput: "motor", lightPorts: [1], lightLevel: 100, lightReverse: false,
  };
  function loadSettings() {
    try {
      const saved = JSON.parse(localStorage.getItem(SETTINGS_KEY) || "{}");
      // ค่าที่บันทึกก่อนมีตัวเลือกสลับขั้ว ใช้ "relay" เป็นค่าเริ่มต้นเดิม ทีมยืนยันแล้วว่าไฟต่อที่ช่อง Outputs
      if (saved.lightOutput === "relay" && !("lightReverse" in saved)) saved.lightOutput = "motor";
      // ค่าเดิมเก็บไว้ช่องเดียว (lightPort) ย้ายมาเป็นรายการช่อง
      if (!Array.isArray(saved.lightPorts) && saved.lightPort) saved.lightPorts = [Number(saved.lightPort)];
      delete saved.lightPort;
      return Object.assign({}, DEFAULT_SETTINGS, saved);
    }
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
      tempCalibrated: !!s.tempCal,
      irRaw,
      cuvettePresent: irRaw == null ? null : (s.irPresentWhenHigh ? irRaw >= s.irThreshold : irRaw <= s.irThreshold),
      light: lightState(report, s),
    };
  }

  /** ช่องไฟที่ตั้งไว้ เรียงและไม่ซ้ำ (รองรับค่าเดิมแบบช่องเดียว lightPort) */
  function lightPortsOf(s) {
    const raw = Array.isArray(s.lightPorts) ? s.lightPorts : [s.lightPort || 1];
    const ports = [...new Set(raw.map(Number).filter((p) => p >= 1 && p <= 4))].sort();
    return ports.length ? ports : [1];
  }
  /** ชื่อช่องตามที่พิมพ์บนบอร์ด เช่น "output3 + output4" */
  function lightPortNames(s) {
    return lightPortsOf(s).map((p) => (s.lightOutput === "motor" ? "output" : "relay") + p).join(" + ");
  }

  /** สถานะไฟตามที่บอร์ดรายงานกลับมา { on, pct, ports: [{ port, on, pct }], partial }
   *  on = ทุกช่องเปิด, partial = เปิดแค่บางช่อง, pct = ความสว่างต่ำสุดของช่องที่เปิด */
  function lightState(report, s) {
    if (!report || !report.relays) return null;
    const ports = lightPortsOf(s).map((port) => {
      const i = port - 1;
      if (s.lightOutput === "motor") {
        const on = !!(report.motors.onOff & (1 << i));
        return { port, on, pct: on ? Math.round(report.motors.power[i] * 100 / 255) : 0 };
      }
      const pct = report.relays.power[i];
      return { port, on: pct > 0, pct };
    });
    const lit = ports.filter((p) => p.on);
    return { on: lit.length === ports.length, pct: lit.length ? Math.min(...lit.map((p) => p.pct)) : 0,
      ports, partial: lit.length > 0 && lit.length < ports.length };
  }

  // ---------------------------------------------------------------- สอบเทียบเซนเซอร์
  /** สรุปค่าดิบที่เก็บได้ช่วงหนึ่ง { n, mean, sd, min, max } */
  function summarize(values) {
    const v = (values || []).filter((x) => Number.isFinite(x));
    if (!v.length) return null;
    const n = v.length, mean = v.reduce((a, b) => a + b, 0) / n;
    const sd = n > 1 ? Math.sqrt(v.reduce((a, b) => a + (b - mean) ** 2, 0) / (n - 1)) : 0;
    return { n, mean, sd, min: Math.min(...v), max: Math.max(...v) };
  }

  /** เส้นตรง °C = ค่าดิบ × scale + offset จากจุดเทียบ [{ raw, ref }] ด้วยกำลังสองน้อยที่สุด */
  function fitTemperature(points) {
    const p = (points || []).filter((q) => Number.isFinite(q.raw) && Number.isFinite(q.ref));
    if (p.length < 2) return null;
    const n = p.length;
    const mx = p.reduce((a, q) => a + q.raw, 0) / n, my = p.reduce((a, q) => a + q.ref, 0) / n;
    const sxx = p.reduce((a, q) => a + (q.raw - mx) ** 2, 0);
    if (sxx < 1e-9) return null;                       // ค่าดิบเท่ากันทุกจุด คำนวณความชันไม่ได้
    const scale = p.reduce((a, q) => a + (q.raw - mx) * (q.ref - my), 0) / sxx;
    const offset = my - scale * mx;
    const residuals = p.map((q) => q.ref - (q.raw * scale + offset));
    const ssTot = p.reduce((a, q) => a + (q.ref - my) ** 2, 0);
    const ssRes = residuals.reduce((a, r) => a + r * r, 0);
    return { scale, offset, n, residuals, r2: ssTot > 0 ? 1 - ssRes / ssTot : 1,
      maxResidual: Math.max(...residuals.map(Math.abs)),
      refMin: Math.min(...p.map((q) => q.ref)), refMax: Math.max(...p.map((q) => q.ref)) };
  }

  /** เกณฑ์ IR จากค่าตอนไม่มีแท่นกับตอนมีแท่น (ผลจาก summarize) */
  function irThresholdFrom(empty, present) {
    if (!empty || !present) return null;
    const presentWhenHigh = present.mean > empty.mean;
    const lowSide = presentWhenHigh ? empty : present, highSide = presentWhenHigh ? present : empty;
    const overlap = highSide.min <= lowSide.max;
    // กึ่งกลางระหว่างขอบของสองช่วง ถ้าช่วงซ้อนกันใช้กึ่งกลางของค่าเฉลี่ย
    const threshold = Math.round(overlap ? (empty.mean + present.mean) / 2 : (lowSide.max + highSide.min) / 2);
    const gap = Math.abs(present.mean - empty.mean);
    const noise = Math.max(empty.sd, present.sd, 1);
    return { threshold, presentWhenHigh, gap, overlap, ok: !overlap && gap >= 6 * noise };
  }

  /** เทียบค่าตอนนี้กับจุดเริ่มต้นของการทดลองครั้งนั้น
   *  delta = ตอนนี้ − เริ่ม, pct = ตอนนี้ ÷ เริ่ม × 100, absorb = log10(เริ่ม ÷ ตอนนี้)  (แบบเดียวกับค่า A) */
  function relativeTo(start, now) {
    if (!Number.isFinite(start) || !Number.isFinite(now)) return null;
    const delta = now - start;
    const pct = start !== 0 ? (now / start) * 100 : null;
    const absorb = start > 0 && now > 0 ? Math.log10(start / now) : null;
    return { delta, pct, absorb };
  }

  const api = { VENDOR_ID, PRODUCT_ID, FRAME_SIZE, PACKET, parseReport, decodeMessage, buildCommand, commands, hex,
    GoGoLink, loadSettings, saveSettings, readings, lightState, lightPortsOf, lightPortNames, DEFAULT_SETTINGS,
    summarize, fitTemperature, irThresholdFrom, relativeTo };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.GoGo = api;
  // ใช้การเชื่อมต่อเดียวร่วมกันทั้งหน้า
  if (typeof window !== "undefined") root.gogo = new GoGoLink();
})(typeof window !== "undefined" ? window : globalThis);
