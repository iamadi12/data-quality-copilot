import { useEffect, useRef, useState } from "react";
import { count, type Run } from "./api";

/** Every dot is a row, in file order. Held rows light up where they really are. */
export function RowMap({ rows, run, rule }: { rows: number; run: Run | null; rule: string | null }) {
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [width, setWidth] = useState(0);
  const cells = run?.map.cells ?? Math.min(rows, 3000);

  useEffect(() => {
    const watcher = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    watcher.observe(box.current!);
    return () => watcher.disconnect();
  }, []);

  useEffect(() => {
    if (!width || !canvas.current) return;
    const step = width < 600 ? 7 : 10;
    const across = Math.max(1, Math.floor(width / step));
    const down = Math.ceil(cells / across);
    const scale = window.devicePixelRatio || 1;
    const el = canvas.current;
    el.width = width * scale;
    el.height = down * step * scale;
    el.style.height = `${down * step}px`;
    const ink = el.getContext("2d")!;
    ink.scale(scale, scale);
    const color = (name: string) => getComputedStyle(el).getPropertyValue(name).trim();
    const paint = { wait: color("--wait"), pass: color("--pass"), held: color("--held"), dim: color("--held-dim") };
    const held = new Map(run?.map.held ?? []);

    const draw = (upTo: number) => {
      ink.clearRect(0, 0, width, down * step);
      for (let i = 0; i < cells; i++) {
        const broken = held.get(i);
        const done = run && i < upTo;
        ink.fillStyle = !done ? paint.wait : !broken ? paint.pass : rule && !broken.includes(rule) ? paint.dim : paint.held;
        ink.beginPath();
        ink.arc((i % across) * step + step / 2, Math.floor(i / across) * step + step / 2, step * (done && broken ? 0.44 : 0.27), 0, 7);
        ink.fill();
      }
    };
    const seen = el.dataset.run === run?.id;
    el.dataset.run = run?.id ?? "";
    if (!run || seen || matchMedia("(prefers-reduced-motion: reduce)").matches) return draw(cells);
    let frame = 0;
    const start = performance.now();
    const sweep = (now: number) => {
      const part = Math.min(1, (now - start) / 1100);
      draw(cells * part);
      if (part < 1) frame = requestAnimationFrame(sweep);
    };
    frame = requestAnimationFrame(sweep);
    return () => cancelAnimationFrame(frame);
  }, [width, cells, run, rule]);

  const label = run
    ? `Map of ${count(rows)} rows: ${count(run.clean)} clean, ${count(run.held)} held back`
    : `Map of ${count(rows)} rows, not checked yet`;
  return (
    <div className="map" ref={box}>
      <canvas ref={canvas} role="img" aria-label={label} />
    </div>
  );
}
