// ตัวช่วยที่ใช้ร่วมกันทุกหน้า: แผนที่ป้ายสถานี, กราฟ, วันที่ภาษาไทย
(function () {
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const TH_MONTHS = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."];

  // หน้าเว็บที่มีกราฟหรือแผนที่วาดสีตอนโหลด: สลับโหมดแล้ววาดใหม่ทั้งหน้า
  window.addEventListener("ae-theme", () => { if (window.Chart || window.L) location.reload(); });

  window.AE = {
    css,
    levelColor(level) {
      return css({ low: "--green", near: "--yellow", high: "--red" }[level] || "--plate");
    },
    // สีของแต่ละแหล่งน้ำในกราฟ: ไม่ใช้แดง/เหลือง/เขียว เพราะสงวนไว้ให้ระดับความเสี่ยง
    palette() {
      return [css("--sky"), css("--ink"), "#4f8fc0", "#7d93a8", "#2b5f88", "#9db3c7", "#5aa7d6", "#46617a"];
    },
    thDate(ms, withTime) {
      const d = new Date(ms);
      let s = `${d.getDate()} ${TH_MONTHS[d.getMonth()]} ${String(d.getFullYear() + 543).slice(-2)}`;
      if (withTime) s += ` ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
      return s;
    },

    // แผนที่: แต่ละแหล่งน้ำเป็นป้ายสี่เหลี่ยมสีตามระดับ (ไม่มีอินเทอร์เน็ตจะเห็นแค่ป้ายบนพื้นเรียบ)
    map(el, sites) {
      const map = L.map(el, { scrollWheelZoom: false }).setView([20.1, 99.9], 9);
      L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 18, attribution: "© OpenStreetMap" }).addTo(map);
      const pts = [];
      sites.filter((s) => s.lat != null && s.lng != null).forEach((s) => {
        const icon = L.divIcon({ className: "", iconSize: [18, 18], iconAnchor: [9, 9],
          html: `<div class="site-sign" style="background:${AE.levelColor(s.level)}"></div>` });
        const m = L.marker([s.lat, s.lng], { icon, title: s.name }).addTo(map);
        m.bindPopup(`<b>${s.name}</b><br>${s.label || "ยังไม่มีผล"}${s.when ? "<br><small>" + s.when + "</small>" : ""}` +
          (s.url ? `<br><a href="${s.url}">ดูรายละเอียด</a>` : ""));
        pts.push([s.lat, s.lng]);
      });
      if (pts.length === 1) map.setView(pts[0], 12);
      else if (pts.length > 1) map.fitBounds(pts, { padding: [30, 30], maxZoom: 12 });
      return map;
    },

    chartDefaults() {
      Chart.defaults.font.family = css("--ui");
      Chart.defaults.color = css("--ink-2");
      Chart.defaults.borderColor = css("--rule");
      Chart.defaults.plugins.tooltip.backgroundColor = css("--ink");
      Chart.defaults.plugins.tooltip.titleColor = css("--plate");
      Chart.defaults.plugins.tooltip.bodyColor = css("--plate");
      Chart.defaults.plugins.tooltip.cornerRadius = 3;
      Chart.defaults.plugins.tooltip.padding = 10;
      Chart.defaults.font.size = 13;
      Chart.defaults.elements.point.pointStyle = "rect";
      Chart.defaults.elements.line.borderWidth = 2;
      Chart.defaults.plugins.legend.labels.usePointStyle = true;
      Chart.defaults.plugins.legend.labels.boxWidth = 10;
      Chart.defaults.plugins.legend.labels.padding = 16;
    },

    timeAxis() {
      return { type: "linear", ticks: { callback: (v) => AE.thDate(v, false), maxTicksLimit: 8 }, grid: { display: false },
        border: { color: css("--ink"), width: 1.5 } };
    },

    // แถบระดับบนกราฟความเข้มข้น: เขียว < 5, เหลือง 5–10, แดง ≥ 10 (จางๆ อยู่หลังเส้น)
    zonePlugin(near, limit) {
      return {
        id: "aeZones",
        beforeDatasetsDraw(chart) {
          const { ctx, chartArea: a, scales: { y } } = chart;
          if (!y) return;
          const band = (from, to, color) => {
            const top = Math.max(a.top, y.getPixelForValue(to)), bottom = Math.min(a.bottom, y.getPixelForValue(from));
            if (bottom <= top) return;
            ctx.save(); ctx.globalAlpha = 0.16; ctx.fillStyle = color; ctx.fillRect(a.left, top, a.right - a.left, bottom - top); ctx.restore();
          };
          band(-1e9, near, css("--green")); band(near, limit, css("--yellow")); band(limit, 1e9, css("--red"));
          [[near, css("--ink")], [limit, css("--red")]].forEach(([v, c]) => {
            const py = y.getPixelForValue(v);
            if (py < a.top || py > a.bottom) return;
            ctx.save(); ctx.strokeStyle = c; ctx.lineWidth = 1.5; ctx.setLineDash([6, 4]);
            ctx.beginPath(); ctx.moveTo(a.left, py); ctx.lineTo(a.right, py); ctx.stroke(); ctx.restore();
          });
        },
      };
    },
  };
})();
