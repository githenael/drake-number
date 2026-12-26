'use client';

import { useState, useEffect, useRef, Suspense } from 'react';
import { useSearchParams, useRouter } from 'next/navigation';
import ArtistSelector from '@/components/ArtistSelector';
import PathViewer, { Bond } from '@/components/PathViewer';
import ComputeProgress from '@/components/ComputeProgress';
import ErrorMessage from '@/components/ErrorMessage';
import RouteTree, { Routes } from '@/components/RouteTree';
import Coverage, { CoverageInfo } from '@/components/Coverage';

function getApiUrl() {
  if (typeof window !== 'undefined') {
    return process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
  }
  return 'http://localhost:8000';
}

interface Artist {
  id: string;
  name: string;
  image_url: string | null;
}

interface PathStep {
  from_artist: string;
  to_artist: string;
  track_id: string;
  track_name: string;
  track_cover_url?: string | null;
  from_artist_image_url?: string | null;
  to_artist_image_url?: string | null;
}

interface Strongest { steps: number; path: (PathStep & { bond: Bond })[] }

interface ComputeResult {
  source: { id: string; name: string; image_url?: string | null };
  target: { id: string; name: string; image_url?: string | null };
  steps: number;
  coverage?: CoverageInfo;
  path: PathStep[];
  routes?: Routes;
}

/** One tap from an empty page to an answer. Names, so they never go stale. */
const EXAMPLES = [['The Beatles', 'Drake'], ['Jordan Ward', 'Jorjiana'], ['Adele', 'Kendrick Lamar'], ['Black Coffee', 'Taylor Swift']];

const RECHECK_MS = 4000;
const MAX_RECHECKS = 12;

/** An artist picked from the list, or just the name someone typed. */
type Asked = { id: string } | { name: string };
const asking = (artist: Artist | null | undefined, typed: string): Asked | null =>
  artist ? { id: artist.id } : typed.trim() ? { name: typed.trim() } : null;

const DRAKE: Artist = { id: '3TVXtAsR1Inumwj472S9r4', name: 'Drake', image_url: null };

function HomeContent() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const [sourceArtist, setSourceArtist] = useState<Artist | null | undefined>(null);
  const [targetArtist, setTargetArtist] = useState<Artist | null | undefined>(DRAKE);
  // What's in each box when nobody has been picked from the list
  const [sourceText, setSourceText] = useState('');
  const [targetText, setTargetText] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<{ code?: string; message: string; details?: string; coverage?: CoverageInfo } | null>(null);
  const [result, setResult] = useState<ComputeResult | null>(null);
  const [routes, setRoutes] = useState<Routes | null>(null);
  const [strongest, setStrongest] = useState<Strongest | null>(null);
  const [view, setView] = useState<'tree' | 'list' | 'strongest'>('tree');
  const isUpdatingUrlRef = useRef(false); // Track if we're updating URL ourselves
  const abortControllerRef = useRef<AbortController | null>(null); // For canceling requests
  const latestRef = useRef(''); // the pair on screen, so a slow reply can't show up under another
  const recheckRef = useRef<{ timer?: ReturnType<typeof setTimeout>; abort?: AbortController }>({});

  const stopRechecking = () => {
    clearTimeout(recheckRef.current.timer);
    recheckRef.current.abort?.abort();
  };
  useEffect(() => stopRechecking, []);

  // Update URL query params when compute completes
  const updateUrlParams = (srcId: string, tgtId: string) => {
    isUpdatingUrlRef.current = true;
    const params = new URLSearchParams();
    params.set('src', srcId);
    params.set('tgt', tgtId);
    router.push(`?${params.toString()}`, { scroll: false });
    // Reset flag after URL update completes (Next.js router.push is async)
    setTimeout(() => {
      isUpdatingUrlRef.current = false;
    }, 200);
  };

  // Load artist metadata by ID
  const loadArtistById = async (artistId: string): Promise<Artist | null> => {
    try {
      const apiUrl = getApiUrl();
      const response = await fetch(`${apiUrl}/api/artist/${encodeURIComponent(artistId)}`);
      
      if (!response.ok) {
        console.error(`Failed to load artist ${artistId}: ${response.status}`);
        return null;
      }
      
      const data = await response.json();
      return {
        id: data.id,
        name: data.name || '',
        image_url: data.image_url || null,
      };
    } catch (err) {
      console.error('Error loading artist:', err);
      return null;
    }
  };

  // Handle compute cancellation
  const handleCancelCompute = () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
      setIsLoading(false);
      setError(null);
    }
  };

  // Found after the answer is on screen, because a long one can take a second.
  const loadStrongest = (data: ComputeResult) => {
    if (data.steps < 2) return; // a song together needs no weighing up
    const key = `source=${encodeURIComponent(data.source.id)}&target=${encodeURIComponent(data.target.id)}`;
    latestRef.current = key;
    fetch(`${getApiUrl()}/api/strongest?${key}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((r: Strongest | null) => { if (latestRef.current === key) setStrongest(r); })
      .catch(() => {});
  };

  // Every equally short route we know, for the map. Best effort.
  const loadRoutes = (data: ComputeResult) => {
    if (data.routes) {
      setRoutes(data.routes.songs.length ? data.routes : null);
      return;
    }
    fetch(`${getApiUrl()}/api/routes?source=${encodeURIComponent(data.source.id)}&target=${encodeURIComponent(data.target.id)}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((r: Routes | null) => setRoutes(r && r.steps === data.steps && r.songs.length ? r : null))
      .catch(() => setRoutes(null));
  };

  // The API answers with its best so far while it keeps reading, so ask again until it's done.
  const recheck = (srcId: string, tgtId: string, coverage?: CoverageInfo, tries = 0) => {
    if (coverage?.state !== 'checking' || tries >= MAX_RECHECKS) return;
    const abort = new AbortController();
    recheckRef.current = { abort };
    recheckRef.current.timer = setTimeout(async () => {
      try {
        const response = await fetch(`${getApiUrl()}/api/compute`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ source: { id: srcId }, target: { id: tgtId } }),
          signal: abort.signal,
        });
        const data = await response.json();
        if (abort.signal.aborted) return;
        if (response.ok) {
          setError(null);
          setResult(data);
          loadRoutes(data);
          loadStrongest(data);
        } else if (data.code === 'NO_PATH') {
          setError({ code: data.code, message: data.message, coverage: data.coverage });
        }
        recheck(srcId, tgtId, data.coverage ?? coverage, tries + 1);
      } catch {
        // The answer on screen still stands.
      }
    }, RECHECK_MS);
  };

  // Handle compute (separated from form submission for reuse)
  const handleCompute = async (
    from?: Asked,
    to?: Asked,
    skipUrlUpdate = false
  ) => {
    const source = from ?? asking(sourceArtist, sourceText);
    const target = to ?? asking(targetArtist, targetText);

    if (!source || !target) {
      setError({ message: 'Please select both source and target artists' });
      return;
    }

    // Cancel any existing request
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
    }

    // Create new AbortController for this request
    stopRechecking();
    const abortController = new AbortController();
    abortControllerRef.current = abortController;

    let answered = false;
    setIsLoading(true);
    setError(null);
    setResult(null);
    setRoutes(null);
    setStrongest(null);
    latestRef.current = '';
    setView('tree');

    try {
      const apiUrl = getApiUrl();
      const response = await fetch(`${apiUrl}/api/compute`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          source,
          target,
        }),
        signal: abortController.signal,
      });

      if (!response.ok) {
        const errorData = await response.json();
        const errorCode = errorData.code;
        
        // Special handling for COMPUTE_BUSY - preserve input and show friendly message
        if (errorCode === 'COMPUTE_BUSY') {
          setError({
            code: errorCode,
            message: errorData.message,
            details: errorData.details,
          });
          setIsLoading(false);
          abortControllerRef.current = null;
          return;
        }
        
        setError({
          code: errorCode,
          message: errorData.message || errorData.error || `HTTP error! status: ${response.status}`,
          details: errorData.details,
          coverage: errorData.coverage,
        });
        const found = [errorData.source ?? source, errorData.target ?? target].map((x) => x.id);
        if (found[0] && found[1]) recheck(found[0], found[1], errorData.coverage);
        return;
      }

      const data = await response.json();
      answered = true;
      setResult(data);
      loadRoutes(data);
      loadStrongest(data);
      recheck(data.source.id, data.target.id, data.coverage);

      // Update artist state with metadata from result
      if (data.source) {
        setSourceArtist({
          id: data.source.id,
          name: data.source.name,
          image_url: data.source.image_url || null,
        });
      }
      if (data.target) {
        setTargetArtist({
          id: data.target.id,
          name: data.target.name,
          image_url: data.target.image_url || null,
        });
      }
      
      // Update URL params
      if (!skipUrlUpdate) {
        updateUrlParams(data.source.id, data.target.id);
      }
    } catch (err) {
      // Don't show error if request was aborted
      if (err instanceof Error && err.name === 'AbortError') {
        // Request was cancelled - silently return
        return;
      }
      setError({
        message: err instanceof Error ? err.message : 'An unknown error occurred',
      });
    } finally {
      // Only clear loading state if this is still the current request
      if (abortControllerRef.current === abortController) {
        setIsLoading(false);
        abortControllerRef.current = null;
      }
    }
    return answered;
  };

  // Load artists from URL params on mount
  useEffect(() => {
    // Skip if we just updated the URL ourselves
    if (isUpdatingUrlRef.current) {
      return;
    }
    
    const srcId = searchParams.get('src');
    const tgtId = searchParams.get('tgt');
    
    if (!srcId || !tgtId) {
      return;
    }
    
    // Check if current artists already match URL params (avoid recomputing)
    if (sourceArtist?.id === srcId && targetArtist?.id === tgtId) {
      return;
    }
    
    // The answer brings both names with it. Only look them up if there isn't one.
    setSourceArtist(undefined);
    setTargetArtist(undefined);
    handleCompute({ id: srcId }, { id: tgtId }, true).then((answered) => {
      if (answered) return;
      loadArtistById(srcId).then((artist) => artist && setSourceArtist(artist));
      loadArtistById(tgtId).then((artist) => artist && setTargetArtist(artist));
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    handleCompute();
  };

  return (
    <main className="page">
      <p className="lede">Any two artists are only a few shared songs apart. Pick two and see the shortest way between them.</p>

      <form onSubmit={handleSubmit} className="planner">
        <div className="stops">
          <div className="stop">
            <label htmlFor="source">From</label>
            <ArtistSelector
              id="source"
              placeholder="Type an artist"
              selectedArtist={sourceArtist}
              onSelect={(artist) => {
                setSourceArtist(artist);
                setError(null);
              }}
              onType={(text) => {
                setSourceArtist(undefined);
                setSourceText(text);
              }}
            />
          </div>
          <div className="stop">
            <label htmlFor="target">To</label>
            <ArtistSelector
              id="target"
              placeholder="Type an artist"
              selectedArtist={targetArtist}
              onSelect={(artist) => {
                setTargetArtist(artist);
                setError(null);
              }}
              onType={(text) => {
                setTargetArtist(undefined);
                setTargetText(text);
              }}
            />
          </div>
        </div>
        <div className="actions">
          <button type="submit" disabled={isLoading || !asking(sourceArtist, sourceText) || !asking(targetArtist, targetText)} className="go">
            {isLoading ? 'Finding the route' : 'Find the route'}
          </button>
          {isLoading && (
            <button type="button" onClick={handleCancelCompute} className="plain">Cancel</button>
          )}
        </div>
      </form>

      {!result && !error && !isLoading && (
        <p className="examples">
          Or try{' '}
          {EXAMPLES.map(([from, to]) => (
            <button type="button" className="plain" key={from} onClick={() => handleCompute({ name: from }, { name: to })}>{from} to {to}</button>
          ))}
        </p>
      )}

      {isLoading && <ComputeProgress />}

      {error && !isLoading && (
        <ErrorMessage code={error.code} message={error.message} details={error.details} coverage={error.coverage} />
      )}

      {result && !isLoading && (
        <section className="answer">
          <div className="answer-head">
            <h2>{result.source.name} is {result.coverage && !result.coverage.checked ? 'at most ' : ''}{result.steps} {result.steps === 1 ? 'song' : 'songs'} from {result.target.name}</h2>
            {routes && (
              <div className="view-toggle" role="group" aria-label="Route view">
                <button type="button" className={view === 'tree' ? 'on' : ''} aria-pressed={view === 'tree'} onClick={() => setView('tree')}>All routes</button>
                <button type="button" className={view === 'list' ? 'on' : ''} aria-pressed={view === 'list'} onClick={() => setView('list')}>One route</button>
                {strongest && <button type="button" className={view === 'strongest' ? 'on' : ''} aria-pressed={view === 'strongest'} onClick={() => setView('strongest')}>Strongest</button>}
              </div>
            )}
          </div>
          {result.coverage && <Coverage coverage={result.coverage} steps={result.steps} />}
          {view === 'strongest' && strongest ? (
            <>
              <p className="coverage">
                <b>The strongest route</b> goes through artists who have worked together the most.{' '}
                {strongest.steps > result.steps
                  ? `It takes ${strongest.steps - result.steps} more ${strongest.steps - result.steps === 1 ? 'song' : 'songs'} than the shortest.`
                  : 'Here it’s as short as the shortest.'}
              </p>
              <PathViewer result={{ ...result, ...strongest }} />
            </>
          ) : routes && view === 'tree' ? <RouteTree routes={routes} /> : <PathViewer result={result} />}
        </section>
      )}
    </main>
  );
}

export default function Home() {
  return (
    <Suspense fallback={
      <main className="page" />
    }>
      <HomeContent />
    </Suspense>
  );
}

