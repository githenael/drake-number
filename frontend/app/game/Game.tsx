'use client';

import React, { useCallback, useEffect, useRef, useState } from 'react';
import { lineColor } from '@/lib/lines';
import RouteTree, { Routes } from '@/components/RouteTree';

function apiUrl() {
  return process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
}

async function post<T>(path: string, body: unknown): Promise<T> {
  const res = await fetch(`${apiUrl()}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || 'Something went wrong.');
  return data as T;
}

interface ArtistRef { id: string; name: string }
interface Puzzle {
  puzzle_id: string;
  source: ArtistRef;
  target: ArtistRef;
  par: number | null;
  time_limit: number;
}
interface ChainStep { artist_name: string; track_name: string; rarity: number }
interface RunPayload { run_id: string; puzzle: Puzzle; seconds_left: number; chain: ChainStep[]; finished: boolean }
interface GuessPayload { hop: ChainStep & { artist_id: string }; hops?: (ChainStep & { artist_id: string })[]; verified?: { artist_name: string; track_name: string } | null; reached: boolean; seconds_left: number }
interface Result {
  reached: boolean;
  hops: number;
  par: number | null;
  old_par?: number | null;
  beat_par?: boolean;
  seconds_left: number;
  points: Record<string, number>;
  score: number;
  chain: (ChainStep & { popularity: number | null })[];
  optimal: { artist_name: string; via_track_name: string; next_artist_name: string }[];
  routes?: Routes | null;
  share: string;
}

/** Text box with autocomplete over every artist in the game's graph. */
function ArtistInput({
  value, onChange, onPick, placeholder, disabled, autoFocus,
}: {
  value: string;
  onChange: (v: string) => void;
  onPick: (a: ArtistRef) => void;
  placeholder: string;
  disabled?: boolean;
  autoFocus?: boolean;
}) {
  const [options, setOptions] = useState<ArtistRef[]>([]);
  const [typing, setTyping] = useState(false); // only suggest while the player is typing
  useEffect(() => {
    if (!typing || !value.trim()) { setOptions([]); return; }
    const ctrl = new AbortController();
    const t = setTimeout(() => {
      fetch(`${apiUrl()}/api/game/suggest?q=${encodeURIComponent(value)}`, { signal: ctrl.signal })
        .then((r) => r.json()).then(setOptions).catch(() => {});
    }, 120);
    return () => { clearTimeout(t); ctrl.abort(); };
  }, [value, typing]);

  return (
    <div className="ac">
      <input
        value={value}
        onChange={(e) => { setTyping(true); onChange(e.target.value); }}
        onBlur={() => setTyping(false)}
        onKeyDown={(e) => { if (e.key === 'Enter') { setTyping(false); setOptions([]); } }}
        placeholder={placeholder}
        disabled={disabled}
        autoFocus={autoFocus}
        aria-label={placeholder}
      />
      {options.length > 0 && (
        <ul role="listbox">
          {options.map((o) => (
            <li key={o.id}>
              <button type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => { setTyping(false); setOptions([]); onPick(o); }}>{o.name}</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const line = (i: number) => ({ '--c': lineColor(i) }) as React.CSSProperties;

function rarityLabel(r: number) {
  if (r >= 70) return 'deep cut';
  if (r >= 40) return 'lesser-known';
  return 'big names';
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`;

export default function GamePage() {
  const [mode, setMode] = useState<'daily' | 'custom'>('daily');
  const [customA, setCustomA] = useState<ArtistRef | null>(null);
  const [customB, setCustomB] = useState<ArtistRef | null>(null);
  const [textA, setTextA] = useState('');
  const [textB, setTextB] = useState('');
  const [run, setRun] = useState<RunPayload | null>(null);
  const [chain, setChain] = useState<ChainStep[]>([]);
  const [guess, setGuess] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const [result, setResult] = useState<Result | null>(null);
  const [secondsLeft, setSecondsLeft] = useState(0);
  const [copied, setCopied] = useState(false);
  const deadline = useRef<number>(0);

  const finish = useCallback(async (runId: string) => {
    try {
      setResult(await post<Result>('/api/game/finish', { run_id: runId }));
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  // Countdown shown to the player; the server keeps the real clock.
  useEffect(() => {
    if (!run || result) return;
    const id = setInterval(() => {
      const left = Math.max(0, (deadline.current - Date.now()) / 1000);
      setSecondsLeft(left);
      if (left <= 0) { clearInterval(id); finish(run.run_id); }
    }, 200);
    return () => clearInterval(id);
  }, [run, result, finish]);

  const start = async () => {
    setError(null); setNotice(null); setResult(null); setChain([]); setGuess(''); setCopied(false);
    try {
      const body = mode === 'custom'
        ? { mode, source_id: customA?.id, target_id: customB?.id, source_name: textA, target_name: textB }
        : { mode };
      const r = await post<RunPayload>('/api/game/start', body);
      deadline.current = Date.now() + r.seconds_left * 1000;
      setSecondsLeft(r.seconds_left);
      setRun(r);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const submitGuess = async (value: string) => {
    if (!run || !value.trim()) return;
    setError(null); setNotice(null);
    // A guess can take a few seconds to check.
    const slow = setTimeout(() => setChecking(true), 600);
    try {
      const g = await post<GuessPayload>('/api/game/guess', { run_id: run.run_id, guess: value });
      deadline.current = Date.now() + g.seconds_left * 1000; // the server gives back time spent checking
      if (g.verified) setNotice(`New song unlocked: "${g.verified.track_name}". We didn't know about this one, so it's now in the game.`);
      setChain((c) => [...c, ...(g.hops ?? [g.hop])]);
      setGuess('');
      if (g.reached) finish(run.run_id);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      clearTimeout(slow); setChecking(false);
    }
  };

  const undo = async () => {
    if (!run) return;
    const r = await post<RunPayload>('/api/game/undo', { run_id: run.run_id });
    setChain(r.chain);
  };

  const share = async () => {
    if (!result) return;
    try { await navigator.clipboard.writeText(result.share); setCopied(true); } catch { setCopied(false); }
  };

  const current = chain.length ? chain[chain.length - 1].artist_name : run?.puzzle.source.name;
  const pct = run ? (secondsLeft / run.puzzle.time_limit) * 100 : 100;

  return (
    <main className="page">
      {!run && <p className="lede">Get from one artist to another, one shared song at a time, before the clock runs out.</p>}

      {result && (
        <section className="panel">
          <h2>{result.reached ? `You made it! ${result.score} points` : result.seconds_left > 0 ? "Here's the best route" : 'Out of time'}</h2>
          {result.beat_par && (
            <p className="beat">You found a shorter route than we knew{result.old_par != null ? ` (ours was ${result.old_par} steps)` : ''}. It&apos;s now the best route for everyone.</p>
          )}
          {result.reached && (
            <ul className="points">
              <li>Reached {run?.puzzle.target.name} <b>+{result.points.base}</b></li>
              {result.points.extra_hops < 0 && <li>{plural(result.hops - (result.par ?? result.hops), 'step')} longer than the best route <b>{result.points.extra_hops}</b></li>}
              <li>Time left ({result.seconds_left}s) <b>+{result.points.time_bonus}</b></li>
              <li>Lesser-known artists <b>+{result.points.rarity}</b></li>
              {result.points.new_route > 0 && <li>Shorter route than ours <b>+{result.points.new_route}</b></li>}
            </ul>
          )}
          {result.chain.length > 0 && (
            <>
              <h3>Your route ({result.hops} {result.hops === 1 ? 'step' : 'steps'})</h3>
              <ol className="chain">
                <li><span className="artist">{run?.puzzle.source.name}</span></li>
                {result.chain.map((c, i) => (
                  <li key={i} style={line(i)}><span className="via">{c.track_name} <em className="tag">{rarityLabel(c.rarity)}, +{c.rarity}</em></span> <span className="artist">{c.artist_name}</span></li>
                ))}
              </ol>
            </>
          )}
          {result.routes && result.routes.songs.length > 0 ? (
            <RouteTree routes={result.routes} title={`Best possible ${result.routes.route_count === 1 ? 'route' : 'routes'} (${result.routes.steps} ${result.routes.steps === 1 ? 'step' : 'steps'})`} />
          ) : (<>
          <h3>Best possible route ({result.par ?? '—'} {result.par === 1 ? 'step' : 'steps'})</h3>
          <ol className="chain">
            {result.optimal.length > 0 && <li><span className="artist">{result.optimal[0].artist_name}</span></li>}
            {result.optimal.map((s, i) => (
              <li key={i} style={line(i)}><span className="via">{s.via_track_name}</span><span className="artist">{s.next_artist_name}</span></li>
            ))}
          </ol>
          </>)}
          <pre className="share">{result.share}</pre>
          <button className="plain" onClick={share}>{copied ? 'Copied!' : 'Copy my score'}</button>
        </section>
      )}

      {!run || result ? (
        <section className="panel">
          <div className="modes" role="tablist">
            <button className={mode === 'daily' ? 'on' : ''} onClick={() => setMode('daily')}>Today&apos;s puzzle</button>
            <button className={mode === 'custom' ? 'on' : ''} onClick={() => setMode('custom')}>Pick artists</button>
          </div>
          {mode === 'custom' && (
            <div className="pickers">
              <ArtistInput value={customA ? customA.name : textA} onChange={(v) => { setCustomA(null); setTextA(v); }} onPick={setCustomA} placeholder="Start artist" />
              <ArtistInput value={customB ? customB.name : textB} onChange={(v) => { setCustomB(null); setTextB(v); }} onPick={setCustomB} placeholder="End artist" />
            </div>
          )}
<p className="rules">
            Name an artist who has a song with the start artist, then someone who has a song with <em>them</em>, until you reach the end. The last song fills in by itself. You have 90 seconds. Fewer steps, a faster finish and lesser-known artists all score more.
          </p>
          <button className="go" onClick={start} disabled={mode === 'custom' && (!(customA || textA.trim()) || !(customB || textB.trim()))}>
            {result ? 'Play again' : 'Start'}
          </button>
        </section>
      ) : null}

      {run && !result && (
        <section className="panel">
          <div className="goal">
            {run.puzzle.source.name} <span>to</span> {run.puzzle.target.name}
            {run.puzzle.par !== null && <span className="par">best route: {run.puzzle.par} {run.puzzle.par === 1 ? 'step' : 'steps'}</span>}
          </div>
          <div className={secondsLeft <= 15 ? 'timer low' : 'timer'} role="timer" aria-label={`${Math.ceil(secondsLeft)} seconds left`}>
            <div className="rail"><div className="bar" style={{ width: `${pct}%` }} /></div>
            <b>{Math.ceil(secondsLeft)}s</b>
          </div>
          <ol className="chain">
            <li><span className="artist">{run.puzzle.source.name}</span></li>
            {chain.map((c, i) => (
              <li key={i} style={line(i)}>
                <span className="via">{c.track_name} <em className="tag">{rarityLabel(c.rarity)}, +{c.rarity}</em></span>
                <span className="artist">{c.artist_name}</span>
              </li>
            ))}
          </ol>
          <div className="chain-end">{run.puzzle.target.name}</div>
          <p className="now">You&apos;re at <strong>{current}</strong>. Get to <strong>{run.puzzle.target.name}</strong>.</p>
          <form className="guess" onSubmit={(e) => { e.preventDefault(); submitGuess(guess); }}>
            <ArtistInput value={guess} onChange={setGuess} onPick={(a) => submitGuess(a.id)} placeholder={`Who has a song with ${current}?`} autoFocus />
            <button className="go" type="submit">Add</button>
          </form>
          <div className="row">
            <button className="plain" onClick={undo} disabled={!chain.length}>Undo</button>
            <button className="plain" onClick={() => finish(run.run_id)}>Show answer</button>
          </div>
        </section>
      )}

      {checking && <p className="search-indicator">Checking for that song…</p>}
      {notice && <p className="notice">{notice}</p>}
      {error && <p className="error" role="alert">{error}</p>}
    </main>
  );
}
