'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import NavTabs from '@/components/NavTabs';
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
      <style jsx>{`
        .ac { position: relative; flex: 1; }
        input { width: 100%; padding: 0.75rem; border: 1px solid #ccc; border-radius: 6px; font-size: 1rem; box-sizing: border-box; }
        ul { position: absolute; z-index: 5; left: 0; right: 0; margin: 4px 0 0; padding: 0; list-style: none; background: white; border: 1px solid #ddd; border-radius: 6px; box-shadow: 0 6px 18px rgba(0,0,0,0.08); }
        li button { width: 100%; text-align: left; padding: 0.6rem 0.75rem; background: none; border: none; cursor: pointer; font-size: 0.95rem; }
        li button:hover { background: #f2fbf5; }
      `}</style>
    </div>
  );
}

function rarityLabel(r: number) {
  if (r >= 70) return 'deep cut';
  if (r >= 40) return 'lesser-known';
  return 'popular song';
}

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
    // A guess we don't know gets checked on Spotify, which can take a few seconds.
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
    <div className="container">
      <header>
        <h1>🎵 Drake Number</h1>
        <p className="subtitle">Get from one artist to another using songs they made together.</p>
        <NavTabs />
      </header>

      {result && (
        <section className="card">
          <h2>{result.reached ? `You made it! ${result.score} points` : result.seconds_left > 0 ? "Here's the best route" : 'Out of time'}</h2>
          {result.beat_par && (
            <p className="beat">🏆 You found a shorter route than we knew{result.old_par != null ? ` (ours was ${result.old_par} steps)` : ''}. It&apos;s now the best route for everyone.</p>
          )}
          {result.reached && (
            <ul className="points">
              <li>Reached {run?.puzzle.target.name} <b>+{result.points.base}</b></li>
              {result.points.extra_hops < 0 && <li>{result.hops - (result.par ?? result.hops)} more step(s) than the best route <b>{result.points.extra_hops}</b></li>}
              <li>Time left ({result.seconds_left}s) <b>+{result.points.time_bonus}</b></li>
              <li>Lesser-known songs <b>+{result.points.rarity}</b></li>
              {result.points.new_route > 0 && <li>Shorter route than ours <b>+{result.points.new_route}</b></li>}
            </ul>
          )}
          {result.chain.length > 0 && (
            <>
              <h3>Your route ({result.hops} {result.hops === 1 ? 'step' : 'steps'})</h3>
              <ol className="chain small">
                <li><span className="artist">{run?.puzzle.source.name}</span></li>
                {result.chain.map((c, i) => (
                  <li key={i}><span className="via">♪ {c.track_name} <em className={`tag r${c.rarity >= 70 ? 3 : c.rarity >= 40 ? 2 : 1}`}>{rarityLabel(c.rarity)} +{c.rarity}</em></span> <span className="artist">{c.artist_name}</span></li>
                ))}
              </ol>
            </>
          )}
          {result.routes && result.routes.songs.length > 0 ? (
            <RouteTree routes={result.routes} title={`Best possible ${result.routes.route_count === 1 ? 'route' : 'routes'} (${result.routes.steps} ${result.routes.steps === 1 ? 'step' : 'steps'})`} />
          ) : (<>
          <h3>Best possible route ({result.par ?? '—'} {result.par === 1 ? 'step' : 'steps'})</h3>
          <ol className="chain small">
            {result.optimal.map((s, i) => (
              <li key={i}><span className="artist">{s.artist_name}</span> <span className="via">♪ {s.via_track_name}</span></li>
            ))}
            {result.optimal.length > 0 && <li><span className="artist">{result.optimal[result.optimal.length - 1].next_artist_name}</span></li>}
          </ol>
          </>)}
          <pre className="share">{result.share}</pre>
          <button className="ghost" onClick={share}>{copied ? 'Copied!' : 'Copy my score'}</button>
        </section>
      )}

      {!run || result ? (
        <section className="card">
          <div className="modes" role="tablist">
            <button className={mode === 'daily' ? 'on' : ''} onClick={() => setMode('daily')}>Today's puzzle</button>
            <button className={mode === 'custom' ? 'on' : ''} onClick={() => setMode('custom')}>Pick artists</button>
          </div>
          {mode === 'custom' && (
            <div className="pickers">
              <ArtistInput value={customA ? customA.name : textA} onChange={(v) => { setCustomA(null); setTextA(v); }} onPick={setCustomA} placeholder="Start artist" />
              <span className="arrow">→</span>
              <ArtistInput value={customB ? customB.name : textB} onChange={(v) => { setCustomB(null); setTextB(v); }} onPick={setCustomB} placeholder="End artist" />
            </div>
          )}
          <p className="rules">
            <strong>How to play:</strong> name an artist who has a song with the start artist, then someone who has a song with <em>them</em>, until you reach the end artist. The last song fills in by itself. You have 90 seconds. Fewer steps, a faster finish and lesser-known songs score more.
          </p>
          <button className="primary" onClick={start} disabled={mode === 'custom' && (!(customA || textA.trim()) || !(customB || textB.trim()))}>
            {result ? 'Play again' : 'Start'}
          </button>
        </section>
      ) : null}

      {run && !result && (
        <section className="card">
          <div className="goal">
            <strong>{run.puzzle.source.name}</strong> → <strong>{run.puzzle.target.name}</strong>
            {run.puzzle.par !== null && <span className="par">best route: {run.puzzle.par} {run.puzzle.par === 1 ? 'step' : 'steps'}</span>}
          </div>
          <div className="timer" aria-label={`${Math.ceil(secondsLeft)} seconds left`}>
            <div className="bar" style={{ width: `${pct}%` }} />
            <span>{Math.ceil(secondsLeft)}s</span>
          </div>
          <ol className="chain">
            <li><span className="artist">{run.puzzle.source.name}</span></li>
            {chain.map((c, i) => (
              <li key={i}>
                <span className="via">♪ {c.track_name} <em className={`tag r${c.rarity >= 70 ? 3 : c.rarity >= 40 ? 2 : 1}`}>{rarityLabel(c.rarity)} +{c.rarity}</em></span>
                <span className="artist">{c.artist_name}</span>
              </li>
            ))}
          </ol>
          <p className="now">You&apos;re at <strong>{current}</strong>. Get to <strong>{run.puzzle.target.name}</strong>.</p>
          <form className="guess" onSubmit={(e) => { e.preventDefault(); submitGuess(guess); }}>
            <ArtistInput value={guess} onChange={setGuess} onPick={(a) => submitGuess(a.id)} placeholder={`Who has a song with ${current}?`} autoFocus />
            <button className="primary" type="submit">Add</button>
          </form>
          <div className="row">
            <button className="ghost" onClick={undo} disabled={!chain.length}>Undo</button>
            <button className="ghost" onClick={() => finish(run.run_id)}>Show answer</button>
          </div>
        </section>
      )}

      {checking && <p className="checking">Checking Spotify for that song…</p>}
      {notice && <p className="notice">{notice}</p>}
      {error && <p className="error" role="alert">{error}</p>}

      <style jsx>{`
        .container { max-width: 800px; margin: 0 auto; padding: 2rem; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Roboto', sans-serif; }
        header { text-align: center; margin-bottom: 2rem; }
        h1 { font-size: 2.5rem; margin: 0; color: #1db954; }
        .subtitle { color: #666; margin-top: 0.5rem; }
        .card { background: #f5f5f5; padding: 1.5rem; border-radius: 8px; margin-bottom: 1.5rem; }
        .modes { display: flex; gap: 0.5rem; margin-bottom: 1rem; }
        .modes button { flex: 1; padding: 0.6rem; border-radius: 6px; border: 1px solid #ccc; background: white; font-weight: 600; cursor: pointer; }
        .modes button.on { border-color: #1db954; color: #1db954; }
        .pickers { display: flex; gap: 0.5rem; align-items: center; margin-bottom: 1rem; }
        .arrow { color: #999; }
        .rules { color: #555; font-size: 0.92rem; line-height: 1.5; }
        .primary { padding: 0.75rem 1.5rem; background: #1db954; color: white; border: none; border-radius: 6px; font-size: 1rem; font-weight: 600; cursor: pointer; }
        .primary:disabled { background: #ccc; cursor: not-allowed; }
        .ghost { padding: 0.5rem 1rem; background: none; border: 1px solid #ccc; border-radius: 6px; cursor: pointer; }
        .goal { font-size: 1.15rem; display: flex; gap: 0.5rem; align-items: baseline; flex-wrap: wrap; }
        .beat { background: #fff6d6; border: 1px solid #f1d27a; border-radius: 6px; padding: 0.6rem 0.75rem; }
        .notice { background: #e8f7ee; border: 1px solid #a6e0bd; color: #17603a; border-radius: 6px; padding: 0.75rem 1rem; }
        .checking { color: #666; font-style: italic; }
        .now { margin: 0.75rem 0 0.5rem; color: #444; }
        .par { margin-left: auto; color: #666; font-size: 0.9rem; }
        .timer { position: relative; height: 10px; background: #e3e3e3; border-radius: 99px; margin: 1rem 0 1.25rem; }
        .bar { position: absolute; inset: 0 auto 0 0; background: #1db954; border-radius: 99px; transition: width 0.2s linear; }
        .timer span { position: absolute; right: 0; top: 14px; font-size: 0.8rem; color: #666; }
        .chain { list-style: none; padding: 0; margin: 0 0 1rem; }
        .chain li { display: flex; flex-direction: column; gap: 0.15rem; padding: 0.35rem 0; }
        .chain.small li { flex-direction: row; gap: 0.5rem; }
        .artist { font-weight: 700; }
        .via { color: #555; font-size: 0.9rem; }
        .tag { font-style: normal; font-size: 0.75rem; padding: 0.1rem 0.45rem; border-radius: 99px; margin-left: 0.35rem; }
        .tag.r1 { background: #eee; color: #555; }
        .tag.r2 { background: #e6f6ec; color: #17803d; }
        .tag.r3 { background: #fff1d6; color: #8a5a00; }
        .guess { display: flex; gap: 0.5rem; }
        .row { display: flex; gap: 0.5rem; margin-top: 0.75rem; }
        .error { background: #fee; border: 1px solid #fcc; color: #c33; padding: 0.75rem 1rem; border-radius: 6px; }
        h2 { margin-top: 0; color: #1db954; }
        .points { list-style: none; padding: 0; }
        .points li { display: flex; justify-content: space-between; padding: 0.3rem 0; border-bottom: 1px solid #e5e5e5; }
        .share { background: white; padding: 0.75rem; border-radius: 6px; white-space: pre-wrap; font-size: 0.9rem; }
      `}</style>
    </div>
  );
}
