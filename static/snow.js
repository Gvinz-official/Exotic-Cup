// Лёгкий снегопад на фоне. Выключается при «уменьшить движение» и в скрытой вкладке.
(() => {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const c = document.createElement("canvas");
  c.setAttribute("aria-hidden", "true");
  Object.assign(c.style, { position: "fixed", inset: "0", width: "100%", height: "100%",
                           pointerEvents: "none", zIndex: "0" });
  document.body.prepend(c);
  const ctx = c.getContext("2d");
  let w = 0, h = 0, dpr = 1, flakes = [], raf = 0;

  function resize() {
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    w = c.clientWidth; h = c.clientHeight;
    c.width = w * dpr; c.height = h * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const n = Math.round(Math.min(90, (w * h) / 9000));
    flakes = Array.from({ length: n }, () => spawn(Math.random() * h));
  }
  function spawn(y) {
    const r = Math.random() * 1.8 + 0.6;
    return { x: Math.random() * w, y, r, vy: r * 0.35 + 0.25, phase: Math.random() * 6.28,
             a: Math.random() * 0.5 + 0.35 };
  }
  function tick(t) {
    ctx.clearRect(0, 0, w, h);
    for (const f of flakes) {
      f.y += f.vy;
      f.x += Math.sin(t / 1600 + f.phase) * 0.35;
      if (f.y > h + 4) Object.assign(f, spawn(-4));
      ctx.globalAlpha = f.a;
      ctx.beginPath(); ctx.arc(f.x, f.y, f.r, 0, 6.283); ctx.fillStyle = "#EAF6FF"; ctx.fill();
    }
    raf = requestAnimationFrame(tick);
  }
  document.addEventListener("visibilitychange", () => {
    cancelAnimationFrame(raf);
    if (!document.hidden) raf = requestAnimationFrame(tick);
  });
  window.addEventListener("resize", resize);
  resize();
  raf = requestAnimationFrame(tick);
})();
