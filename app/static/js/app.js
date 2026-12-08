// ตัวช่วยที่ใช้ร่วมกันของหน้าที่มีกราฟ
(function () {
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

  // หน้าเว็บที่มีกราฟวาดสีตอนโหลด: สลับโหมดแล้ววาดใหม่ทั้งหน้า
  window.addEventListener("ae-theme", () => { if (window.Chart) location.reload(); });

  window.AE = {
    css,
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
  };
})();
