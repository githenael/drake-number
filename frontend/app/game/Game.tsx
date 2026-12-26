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

interface ArtistRef { id: string; name: string; note?: string }
interface Puzzle {
  puzzle_id: string;
  source: ArtistRef;
  target: ArtistRef;
  par: number;
  time_limit: number;
}
interface PastPuzzle { date: string; source: string; target: string; par: number }
interface ChainStep { artist_name: string; track_name: string; rarity: number }
interface RunPayload { run_id: string; puzzle: Puzzle; seconds_left: number; chain: ChainStep[]; finished: boolean }
interface GuessPayload { hops: (ChainStep & { artist_id: string })[]; reached: boolean; seconds_left: number }
interface Result {
  reached: boolean;
  hops: number;
  par: number;
  seconds_left: number;
  points: Record<string, number>;
  score: number;
  chain: (ChainStep & { popularity: number | null })[];
  optimal: { artist_name: string; via_track_name: string; next_artist_name: string }[];
  routes?: Routes | null;
  share: string;
}

/** Text box with autocomplete over every artist in the game. */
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
              <button type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => { setTyping(false); setOptions([]); onPick(o); }}>{o.name}{o.note && <span className="artist-note"> {o.note}</span>}</button>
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

/** "Dec 14", for a date like 2026-12-14. */
const shortDate = (date: string) =>
  new Date(`${date}T12:00:00Z`).toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });

// Best score for each puzzle, kept in this browser only.
const SCORES = 'drake-number-scores';
function readScores(): Record<string, number> {
  try { return JSON.parse(localStorage.getItem(SCORES) || '{}') || {}; } catch { return {}; }
}
function saveScore(date: string, score: number) {
  const scores = readScores();
  scores[date] = Math.max(score, scores[date] ?? 0);
  try { localStorage.setItem(SCORES, JSON.stringify(scores)); } catch { /* storage is off: just don't remember */ }
  return scores;
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`;

export default function GamePage() {
  const [today, setToday] = useState('');
  const [past, setPast] = useState<PastPuzzle[] | null>(null);
  const [pastFailed, setPastFailed] = useState(false);
  const [scores, setScores] = useState<Record<string, number>>({});
  const [run, setRun] = useState<RunPayload | null>(null);
  const [chain, setChain] = useState<ChainStep[]>([]);
  const [guess, setGuess] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [secondsLeft, setSecondsLeft] = useState(0);
  const [copied, setCopied] = useState(false);
  const deadline = useRef<number>(0);

  useEffect(() => {
    setScores(readScores());
    fetch(`${apiUrl()}/api/game/puzzles`)
      .then((r) => { if (!r.ok) throw new Error(); return r.json(); })
      .then((d) => { setToday(d.today); setPast(d.past); })
      .catch(() => setPastFailed(true));
  }, []);

  const finish = useCallback(async (r: RunPayload) => {
    try {
      const res = await post<Result>('/api/game/finish', { run_id: r.run_id });
      setResult(res);
      if (res.reached) setScores(saveScore(r.puzzle.puzzle_id, res.score));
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
      if (left <= 0) { clearInterval(id); finish(run); }
    }, 200);
    return () => clearInterval(id);
  }, [run, result, finish]);

  /** Play the puzzle for a date, or today's. */
  const start = async (date?: string) => {
    setError(null);
    try {
      const r = await post<RunPayload>('/api/game/start', date ? { date } : {});
      setResult(null); setChain([]); setGuess(''); setCopied(false);
      deadline.current = Date.now() + r.seconds_left * 1000;
      setSecondsLeft(r.seconds_left);
      setRun(r);
      window.scrollTo(0, 0);
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const submitGuess = async (value: string) => {
    if (!run || !value.trim()) return;
    setError(null);
    try {
      const g = await post<GuessPayload>('/api/game/guess', { run_id: run.run_id, guess: value });
      deadline.current = Date.now() + g.seconds_left * 1000;
      setChain((c) => [...c, ...g.hops]);
      setGuess('');
      if (g.reached) finish(run);
    } catch (e) {
      setError((e as Error).message);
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
          {result.reached && (
            <ul className="points">
              <li>Reached {run?.puzzle.target.name} <b>+{result.points.base}</b></li>
              {result.points.extra_hops < 0 && <li>{plural(result.hops - result.par, 'step')} longer than the best route <b>{result.points.extra_hops}</b></li>}
              <li>Time left ({result.seconds_left}s) <b>+{result.points.time_bonus}</b></li>
              <li>Lesser-known artists <b>+{result.points.rarity}</b></li>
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
          <h3>Best possible route ({result.par} {result.par === 1 ? 'step' : 'steps'})</h3>
          <ol className="chain">
            {result.optimal.length > 0 && <li><span className="artist">{result.optimal[0].artist_name}</span></li>}
            {result.optimal.map((s, i) => (
              <li key={i} style={line(i)}><span className="via">{s.via_track_name}</span><span className="artist">{s.next_artist_name}</span></li>
            ))}
          </ol>
          </>)}
          <pre className="share">{result.share}</pre>
          <div className="row">
            <button className="plain" onClick={share}>{copied ? 'Copied!' : 'Copy my score'}</button>
            <button className="plain" onClick={() => start(run?.puzzle.puzzle_id)}>Play this one again</button>
          </div>
        </section>
      )}

      {(!run || result) && (<>
        {!(result && run?.puzzle.puzzle_id === today) && (
          <section className="panel">
            <h2>Today&apos;s puzzle</h2>
            <p className="rules">
              Everyone gets the same two artists. Name someone who has a song with the first, then someone who has a song with <em>them</em>, until you reach the second. The last song fills in by itself. You have 90 seconds. Fewer steps, a faster finish and lesser-known artists all score more.
            </p>
            <button className="go" onClick={() => start()}>{scores[today] ? 'Play again' : 'Start'}</button>
            {scores[today] > 0 && <p className="best">Your best today: {scores[today].toLocaleString('en-US')} points</p>}
          </section>
        )}
        <section className="panel">
          <h2>Past puzzles</h2>
          <p className="rules">A new one every day at midnight, New York time. Each stays here for 30 days.</p>
          {pastFailed && <p>Couldn&apos;t load the past puzzles. Reload the page to try again.</p>}
          {past && (
            <ul className="past">
              {past.map((p) => (
                <li key={p.date}>
                  <button type="button" onClick={() => start(p.date)}>
                    <span className="when">{shortDate(p.date)}</span>
                    <span className="who">{p.source} <i>to</i> {p.target}</span>
                    <span className="how">{scores[p.date] ? `${scores[p.date].toLocaleString('en-US')} points` : plural(p.par, 'step')}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      </>)}

      {run && !result && (
        <section className="panel">
          <div className="goal">
            {run.puzzle.source.name} <span>to</span> {run.puzzle.target.name}
            <span className="par">{shortDate(run.puzzle.puzzle_id)}, best route: {run.puzzle.par} {run.puzzle.par === 1 ? 'step' : 'steps'}</span>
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
            <button className="plain" onClick={() => finish(run)}>Show answer</button>
          </div>
        </section>
      )}

      {error && <p className="error" role="alert">{error}</p>}
    </main>
  );
}
