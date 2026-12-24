'use client';

import { useState, useEffect, useRef, Suspense } from 'react';
import { useSearchParams, useRouter } from 'next/navigation';
import ArtistSelector from '@/components/ArtistSelector';
import PathViewer from '@/components/PathViewer';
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

interface ComputeResult {
  source: { id: string; name: string; image_url?: string | null };
  target: { id: string; name: string; image_url?: string | null };
  steps: number;
  coverage?: CoverageInfo;
  path: PathStep[];
  stats: {
    nodes_visited: number;
    api_calls: number;
    cache_hits: number;
    duration: number;
    phases: any[];
  };
}

const DRAKE: Artist = { id: '3TVXtAsR1Inumwj472S9r4', name: 'Drake', image_url: null };

function HomeContent() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const [sourceArtist, setSourceArtist] = useState<Artist | null>(null);
  const [targetArtist, setTargetArtist] = useState<Artist | null>(DRAKE);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<{ code?: string; message: string; details?: string; coverage?: CoverageInfo } | null>(null);
  const [result, setResult] = useState<ComputeResult | null>(null);
  const [routes, setRoutes] = useState<Routes | null>(null);
  const [view, setView] = useState<'tree' | 'list'>('tree');
  const [mode, setMode] = useState<'fast' | 'widen'>('widen');
  const [hasLoadedFromUrl, setHasLoadedFromUrl] = useState(false);
  const isUpdatingUrlRef = useRef(false); // Track if we're updating URL ourselves
  const abortControllerRef = useRef<AbortController | null>(null); // For canceling requests

  // Update URL query params when compute completes
  const updateUrlParams = (srcId: string, tgtId: string, computeMode: 'fast' | 'widen') => {
    isUpdatingUrlRef.current = true;
    const params = new URLSearchParams();
    params.set('src', srcId);
    params.set('tgt', tgtId);
    params.set('mode', computeMode);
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

  // Handle compute (separated from form submission for reuse)
  const handleCompute = async (
    srcId?: string,
    tgtId?: string,
    computeMode?: 'fast' | 'widen',
    skipUrlUpdate = false
  ) => {
    const sourceId = srcId || sourceArtist?.id;
    const targetId = tgtId || targetArtist?.id;
    const useMode = computeMode || mode;

    if (!sourceId || !targetId) {
      setError({ message: 'Please select both source and target artists' });
      return;
    }

    // Cancel any existing request
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
    }

    // Create new AbortController for this request
    const abortController = new AbortController();
    abortControllerRef.current = abortController;

    setIsLoading(true);
    setError(null);
    setResult(null);
    setRoutes(null);

    try {
      const apiUrl = getApiUrl();
      const response = await fetch(`${apiUrl}/api/compute`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          source: { id: sourceId },
          target: { id: targetId },
          mode: useMode,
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
            message: 'A compute is already running. Wait or cancel the other tab.',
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
        return;
      }

      const data = await response.json();
      setResult(data);
      // Every equally short route the cache knows, for the tree view. Best effort.
      if (data?.steps > 0 && data.source?.id && data.target?.id) {
        fetch(`${getApiUrl()}/api/routes?source=${encodeURIComponent(data.source.id)}&target=${encodeURIComponent(data.target.id)}`)
          .then((r) => (r.ok ? r.json() : null))
          .then((r: Routes | null) => setRoutes(r && r.steps === data.steps && r.songs.length ? r : null))
          .catch(() => setRoutes(null));
      }
      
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
        updateUrlParams(data.source.id, data.target.id, useMode);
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
  };

  // Load artists from URL params on mount
  useEffect(() => {
    // Skip if we just updated the URL ourselves
    if (isUpdatingUrlRef.current) {
      return;
    }
    
    const srcId = searchParams.get('src');
    const tgtId = searchParams.get('tgt');
    const urlMode = searchParams.get('mode') as 'fast' | 'widen' | null;
    
    if (!srcId || !tgtId) {
      return;
    }
    
    // Check if current artists already match URL params (avoid recomputing)
    if (sourceArtist?.id === srcId && targetArtist?.id === tgtId) {
      // Still update mode if it changed
      if (urlMode && urlMode !== mode) {
        setMode(urlMode);
      }
      return;
    }
    
    // Only auto-compute if IDs are different from current selection
    const shouldAutoCompute = sourceArtist?.id !== srcId || targetArtist?.id !== tgtId;
    
    setHasLoadedFromUrl(true);
    if (urlMode) {
      setMode(urlMode);
    }
    
    // Load artist metadata and then auto-run compute (only if IDs changed)
    Promise.all([
      loadArtistById(srcId),
      loadArtistById(tgtId),
    ]).then(([src, tgt]) => {
      if (src) setSourceArtist(src);
      if (tgt) setTargetArtist(tgt);
      
      // Auto-run compute only if IDs changed from what we currently have
      if (shouldAutoCompute) {
        handleCompute(srcId, tgtId, urlMode || 'widen', true);
      }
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
            />
          </div>
        </div>
        <div className="actions">
          <button type="submit" disabled={isLoading || !sourceArtist || !targetArtist} className="go">
            {isLoading ? 'Finding the route' : 'Find the route'}
          </button>
          {isLoading && (
            <button type="button" onClick={handleCancelCompute} className="plain">Cancel</button>
          )}
        </div>
      </form>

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
              </div>
            )}
          </div>
          {result.coverage && <Coverage coverage={result.coverage} steps={result.steps} />}
          {routes && view === 'tree' ? <RouteTree routes={routes} /> : <PathViewer result={result} isLoading={false} />}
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

