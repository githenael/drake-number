'use client';

import React, { useCallback, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { lineColor } from '@/lib/lines';
import { creditsUrl, reportUrl } from '@/lib/proof';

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
  const [lines, setLines] = useState<{ key: string; d: string; a: string; b: string; color: string }[]>([]);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const [focus, setFocus] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null); // tapped, not just hovered
  const [more, setMore] = useState({ left: false, right: false }); // songs past each edge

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

  // Each first song starts a line, and later songs take the color of a song leading to them.
  const colors = useMemo(() => {
    const c: Record<string, string> = {};
    (rows[0] || []).forEach((song, i) => { c[song.id] = lineColor(i); });
    for (const row of rows.slice(1)) {
      row.forEach((song, i) => {
        const parents = routes.links.filter((l) => l.to === song.id && c[l.from]);
        c[song.id] = parents.length ? c[parents[i % parents.length].from] : lineColor(i);
      });
    }
    return c;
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

  const checkEdges = useCallback(() => {
    const sc = scroller.current;
    if (!sc) return;
    const left = sc.scrollLeft > 4;
    const right = sc.scrollLeft + sc.clientWidth < sc.scrollWidth - 4;
    setMore((m) => (m.left === left && m.right === right ? m : { left, right }));
  }, []);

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
      // Straight runs with rounded corners, like a transit map. Each line crosses at its own height.
      const color = colors[a] || colors[b];
      const lane = (Number(color.match(/\d/)?.[0] ?? 1) - 3.5) * 5;
      const y1 = p.bottom, y2 = q.top, mid = (y1 + y2) / 2 + lane;
      const dx = q.x - p.x, r = Math.min(10, Math.abs(dx) / 2), dir = Math.sign(dx);
      const d = Math.abs(dx) < 2
        ? `M ${p.x} ${y1} V ${y2}`
        : `M ${p.x} ${y1} V ${mid - r} Q ${p.x} ${mid} ${p.x + dir * r} ${mid} H ${q.x - dir * r} Q ${q.x} ${mid} ${q.x} ${mid + r} V ${y2}`;
      out.push({ key: `${a}>${b}`, a, b, color, d });
    }
    setLines(out);
    setSize({ w: box.scrollWidth, h: box.scrollHeight });
    checkEdges();
  }, [edges, colors, checkEdges]);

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
  const song = routes.songs.find((s) => s.id === picked);
  const credits = creditsUrl(song?.track_id);
  const dim = (id: string) => (lit && !lit.has(id) ? ' dim' : '');

  return (
    <div className="route-tree">
      <div className="rt-head">
        {title && <h3>{title}</h3>}
        <p className="rt-sub">
          {routes.route_count.toLocaleString()} {routeWord} of {routes.steps} {songWord}, the shortest we found.
          {routes.truncated && ' The map shows the best-connected ones.'}
          {(more.left || more.right) && ' Swipe or scroll sideways to see the rest.'}
          {creditsUrl(routes.songs[0]?.track_id) && !song && ' Tap a song to check its credits.'}
        </p>
        {song && credits && (
          <p className="rt-sub">
            <b>{song.track_name}</b>, {song.artists.join(' & ')}. <a href={credits} target="_blank" rel="noreferrer">See the credits on MusicBrainz</a>{' or '}
            <a href={reportUrl(song.track_name, song.artists)} target="_blank" rel="noreferrer">report a wrong link</a>.
          </p>
        )}
      </div>
      <div
        className={`rt-scroll${more.left ? ' more-left' : ''}${more.right ? ' more-right' : ''}`}
        ref={scroller}
        onScroll={checkEdges}
      >
        <div className="rt-canvas" ref={wrap} onClick={(e) => { if (e.target === e.currentTarget) { setFocus(null); setPicked(null); } }}>
          <svg className="rt-lines" width={size.w} height={size.h} aria-hidden="true">
            {lines.map((l) => (
              <path key={l.key} d={l.d} style={{ stroke: l.color }} className={lit && !(lit.has(l.a) && lit.has(l.b)) ? 'dim' : ''} />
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
                  style={{ '--c': colors[s.id] } as React.CSSProperties}
                  className={`rt-song${dim(s.id)}${focus === s.id ? ' on' : ''}`}
                  ref={(el) => { nodes.current[s.id] = el; }}
                  onClick={() => { setFocus(picked === s.id ? null : s.id); setPicked(picked === s.id ? null : s.id); }}
                  onPointerEnter={(e) => { if (e.pointerType === 'mouse') setFocus(s.id); }}
                  onPointerLeave={(e) => { if (e.pointerType === 'mouse') setFocus(picked); }}
                  aria-pressed={focus === s.id}
                  title={`${s.track_name}: ${s.artists.join(' & ')}`}
                >
                  <span className="rt-track">{s.track_name}</span>
                  <span className="rt-who">{s.artists.join(' & ')}</span>
                </button>
              ))}
            </div>
          ))}

          <div className="rt-row">
            <span className="rt-artist end" ref={(el) => { nodes.current[TARGET] = el; }}>{routes.target.name}</span>
          </div>
        </div>
      </div>
    </div>
  );
}
