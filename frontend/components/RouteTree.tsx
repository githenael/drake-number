'use client';

import React, { useCallback, useLayoutEffect, useMemo, useRef, useState } from 'react';

/** Shape returned by GET /api/routes and the game's result.routes. */
export interface RouteSong {
  id: string;
  step: number;
  track_id: string;
  track_name: string;
  from_id: string;
  to_id: string;
  artists: string[];
}
export interface RouteLink { from: string; to: string; via: string }
export interface Routes {
  steps: number;
  route_count: number;
  source: { id: string; name: string };
  target: { id: string; name: string };
  songs: RouteSong[];
  links: RouteLink[];
  truncated: boolean;
}

const SOURCE = '__source';
const TARGET = '__target';

/**
 * Every equally short route between two artists, drawn as a branching tree of
 * songs: the start artist at the top, one row per song in the route, the end
 * artist at the bottom. Two songs connect when they share an artist.
 * Tap or hover a song to light up only the routes that go through it.
 */
export default function RouteTree({ routes, title }: { routes: Routes; title?: string }) {
  const wrap = useRef<HTMLDivElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const nodes = useRef<Record<string, HTMLElement | null>>({});
  const [lines, setLines] = useState<{ key: string; d: string; a: string; b: string }[]>([]);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const [focus, setFocus] = useState<string | null>(null);

  const rows = useMemo(() => {
    const out: RouteSong[][] = Array.from({ length: routes.steps }, () => []);
    for (const s of routes.songs) out[s.step]?.push(s);
    return out;
  }, [routes]);

  // Every edge in the drawing, including start artist -> first songs and last songs -> end artist.
  const edges = useMemo(() => {
    const e: { a: string; b: string }[] = [];
    for (const s of rows[0] || []) e.push({ a: SOURCE, b: s.id });
    for (const l of routes.links) e.push({ a: l.from, b: l.to });
    for (const s of rows[rows.length - 1] || []) e.push({ a: s.id, b: TARGET });
    return e;
  }, [rows, routes.links]);

  // Songs on some route through the focused song: everything above and below it.
  const lit = useMemo(() => {
    if (!focus) return null;
    const up: Record<string, string[]> = {};
    const down: Record<string, string[]> = {};
    for (const { a, b } of edges) {
      (down[a] ||= []).push(b);
      (up[b] ||= []).push(a);
    }
    const seen = new Set<string>([focus]);
    for (const dir of [up, down]) {
      const stack = [focus];
      while (stack.length) {
        const n = stack.pop()!;
        for (const m of dir[n] || []) if (!seen.has(m)) { seen.add(m); stack.push(m); }
      }
    }
    return seen;
  }, [focus, edges]);

  const measure = useCallback(() => {
    const box = wrap.current;
    if (!box) return;
    const r0 = box.getBoundingClientRect();
    const at = (id: string) => {
      const el = nodes.current[id];
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return { x: r.left - r0.left + r.width / 2, top: r.top - r0.top, bottom: r.bottom - r0.top };
    };
    const out = [];
    for (const { a, b } of edges) {
      const p = at(a), q = at(b);
      if (!p || !q) continue;
      const y1 = p.bottom, y2 = q.top, mid = (y1 + y2) / 2;
      out.push({ key: `${a}>${b}`, a, b, d: `M ${p.x} ${y1} C ${p.x} ${mid}, ${q.x} ${mid}, ${q.x} ${y2}` });
    }
    setLines(out);
    setSize({ w: box.scrollWidth, h: box.scrollHeight });
  }, [edges]);

  // Wider than the screen (phones): start scrolled to the middle, where the start artist is.
  useLayoutEffect(() => {
    const sc = scroller.current;
    if (sc && sc.scrollWidth > sc.clientWidth) sc.scrollLeft = (sc.scrollWidth - sc.clientWidth) / 2;
  }, [routes]);

  useLayoutEffect(() => {
    measure();
    const ro = new ResizeObserver(measure);
    if (wrap.current) ro.observe(wrap.current);
    window.addEventListener('resize', measure);
    return () => { ro.disconnect(); window.removeEventListener('resize', measure); };
  }, [measure]);

  const songWord = routes.steps === 1 ? 'song' : 'songs';
  const routeWord = routes.route_count === 1 ? 'route' : 'routes';
  const dim = (id: string) => (lit && !lit.has(id) ? ' dim' : '');

  return (
    <div className="route-tree">
      <div className="rt-head">
        {title && <h3>{title}</h3>}
        <p className="rt-sub">
          {routes.route_count.toLocaleString()} shortest {routeWord}, {routes.steps} {songWord} each
          {routes.truncated && ' · showing the best-connected ones'}
        </p>
      </div>
      <div className="rt-scroll" ref={scroller}>
        <div className="rt-canvas" ref={wrap} onClick={(e) => { if (e.target === e.currentTarget) setFocus(null); }}>
          <svg className="rt-lines" width={size.w} height={size.h} aria-hidden="true">
            {lines.map((l) => (
              <path key={l.key} d={l.d} className={lit && !(lit.has(l.a) && lit.has(l.b)) ? 'dim' : lit ? 'hot' : ''} />
            ))}
          </svg>

          <div className="rt-row">
            <span className="rt-artist" ref={(el) => { nodes.current[SOURCE] = el; }}>{routes.source.name}</span>
          </div>

          {rows.map((row, i) => (
            <div className="rt-row" key={i} data-step={i + 1}>
              {row.map((s) => (
                <button
                  type="button"
                  key={s.id}
                  className={`rt-song${dim(s.id)}${focus === s.id ? ' on' : ''}`}
                  ref={(el) => { nodes.current[s.id] = el; }}
                  onClick={() => setFocus((f) => (f === s.id ? null : s.id))}
                  onPointerEnter={(e) => { if (e.pointerType === 'mouse') setFocus(s.id); }}
                  onPointerLeave={(e) => { if (e.pointerType === 'mouse') setFocus(null); }}
                  aria-pressed={focus === s.id}
                  title={`${s.track_name}: ${s.artists.join(' & ')}`}
                >
                  <span className="rt-track">♪ {s.track_name}</span>
                  <span className="rt-who">{s.artists.join(' · ')}</span>
                </button>
              ))}
            </div>
          ))}

          <div className="rt-row">
            <span className="rt-artist end" ref={(el) => { nodes.current[TARGET] = el; }}>{routes.target.name}</span>
          </div>
        </div>
      </div>

      <style jsx>{`
        .route-tree { margin-top: 1rem; min-width: 0; }
        .rt-head h3 { margin: 0 0 0.25rem; }
        .rt-sub { margin: 0 0 0.75rem; color: #666; font-size: 0.9rem; }
        .rt-scroll { overflow-x: auto; -webkit-overflow-scrolling: touch; padding-bottom: 0.25rem; }
        .rt-canvas { position: relative; display: flex; flex-direction: column; gap: 2.25rem; padding: 0.25rem 0.25rem 0.5rem; width: max-content; min-width: 100%; box-sizing: border-box; }
        .rt-lines { position: absolute; inset: 0; pointer-events: none; overflow: visible; }
        .rt-lines :global(path) { fill: none; stroke: #9bd4b0; stroke-width: 2; transition: opacity 0.15s, stroke 0.15s; }
        .rt-lines :global(path.hot) { stroke: #1db954; stroke-width: 2.5; }
        .rt-lines :global(path.dim) { opacity: 0.15; }
        .rt-row { position: relative; display: flex; justify-content: center; gap: 0.6rem; }
        .rt-artist { background: #1db954; color: white; font-weight: 700; padding: 0.45rem 0.9rem; border-radius: 999px; white-space: nowrap; }
        .rt-artist.end { background: #111; }
        .rt-song { display: flex; flex-direction: column; gap: 0.2rem; text-align: left; width: clamp(7.5rem, 28vw, 9.5rem); flex: 0 0 auto; padding: 0.55rem 0.7rem; background: white; border: 1px solid #d9d9d9; border-radius: 10px; cursor: pointer; font: inherit; transition: opacity 0.15s, border-color 0.15s, box-shadow 0.15s; }
        .rt-song:hover, .rt-song.on { border-color: #1db954; box-shadow: 0 2px 10px rgba(29,185,84,0.18); }
        .rt-song.dim { opacity: 0.3; }
        .rt-track { font-weight: 600; font-size: 0.9rem; line-height: 1.25; overflow-wrap: anywhere; }
        .rt-who { color: #555; font-size: 0.8rem; line-height: 1.25; }
      `}</style>
    </div>
  );
}
