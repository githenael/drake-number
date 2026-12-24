'use client';

import { useState, useEffect, useRef, Suspense } from 'react';
import { useSearchParams, useRouter } from 'next/navigation';
import ArtistSelector from '@/components/ArtistSelector';
import PathViewer from '@/components/PathViewer';
import ComputeProgress from '@/components/ComputeProgress';
import ErrorMessage from '@/components/ErrorMessage';
import NavTabs from '@/components/NavTabs';
import RouteTree, { Routes } from '@/components/RouteTree';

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
  path: PathStep[];
  stats: {
    nodes_visited: number;
    api_calls: number;
    cache_hits: number;
    duration: number;
    phases: any[];
  };
}

function HomeContent() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const [sourceArtist, setSourceArtist] = useState<Artist | null>(null);
  const [targetArtist, setTargetArtist] = useState<Artist | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<{ code?: string; message: string; details?: string } | null>(null);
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
    <div className="container">
      <header>
        <h1>🎵 Drake Number</h1>
        <p className="subtitle">
          Find the shortest collaboration path between any two music artists
        </p>
        <NavTabs />
      </header>

      <main>
        <form onSubmit={handleSubmit} className="search-form">
          <div className="form-group">
            <label htmlFor="source">Source Artist:</label>
            <ArtistSelector
              id="source"
              placeholder="Search for source artist..."
              selectedArtist={sourceArtist}
              onSelect={(artist) => {
                setSourceArtist(artist);
                setError(null);
              }}
            />
          </div>

          <div className="form-group">
            <label htmlFor="target">Target Artist:</label>
            <ArtistSelector
              id="target"
              placeholder="Search for target artist..."
              selectedArtist={targetArtist}
              onSelect={(artist) => {
                setTargetArtist(artist);
                setError(null);
              }}
            />
          </div>

          <div className="submit-group">
            <button
              type="submit"
              disabled={isLoading || !sourceArtist || !targetArtist}
              className="submit-btn"
            >
              {isLoading ? '⏳ Computing...' : 'Find Path'}
            </button>
            {isLoading && (
              <button
                type="button"
                onClick={handleCancelCompute}
                className="cancel-btn"
              >
                Cancel
              </button>
            )}
          </div>
        </form>

        {isLoading && <ComputeProgress />}

        {error && !isLoading && (
          <ErrorMessage
            code={error.code}
            message={error.message}
            details={error.details}
          />
        )}

        {result && !isLoading && routes && (
          <div className="view-toggle" role="tablist" aria-label="Route view">
            <button type="button" className={view === 'tree' ? 'on' : ''} onClick={() => setView('tree')}>All routes</button>
            <button type="button" className={view === 'list' ? 'on' : ''} onClick={() => setView('list')}>One route</button>
          </div>
        )}
        {result && !isLoading && routes && view === 'tree' && <RouteTree routes={routes} />}
        {result && !isLoading && (!routes || view === 'list') && <PathViewer result={result} isLoading={false} />}
      </main>

      <style jsx>{`
        .view-toggle { display: flex; gap: 0.5rem; margin-top: 1.5rem; }
        .view-toggle button { padding: 0.45rem 0.9rem; border-radius: 999px; border: 1px solid #ccc; background: white; cursor: pointer; font: inherit; }
        .view-toggle button.on { border-color: #1db954; color: #1db954; font-weight: 600; }
        .container {
          max-width: 800px;
          margin: 0 auto;
          padding: 2rem;
          font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Roboto', sans-serif;
        }

        header {
          text-align: center;
          margin-bottom: 2rem;
        }

        h1 {
          font-size: 2.5rem;
          margin: 0;
          color: #1db954;
        }

        .subtitle {
          color: #666;
          margin-top: 0.5rem;
        }

        .search-form {
          background: #f5f5f5;
          padding: 2rem;
          border-radius: 8px;
          margin-bottom: 2rem;
          position: relative;
          z-index: 1;
        }

        .form-group {
          margin-bottom: 1.5rem;
          position: relative;
        }

        label {
          display: block;
          margin-bottom: 0.5rem;
          font-weight: 600;
          color: #333;
        }

        .submit-btn {
          width: 100%;
          padding: 1rem;
          background: #1db954;
          color: white;
          border: none;
          border-radius: 4px;
          font-size: 1.1rem;
          font-weight: 600;
          cursor: pointer;
          transition: background 0.2s;
        }

        .submit-btn:hover:not(:disabled) {
          background: #1ed760;
        }

        .submit-btn:disabled {
          background: #ccc;
          cursor: not-allowed;
        }

        .submit-group {
          display: flex;
          gap: 0.75rem;
        }

        .submit-group .submit-btn {
          flex: 1;
        }

        .cancel-btn {
          padding: 1rem 1.5rem;
          background: #ef4444;
          color: white;
          border: none;
          border-radius: 4px;
          font-size: 1rem;
          font-weight: 600;
          cursor: pointer;
          transition: background 0.2s;
        }

        .cancel-btn:hover {
          background: #dc2626;
        }

        .error-message {
          background: #fee;
          border: 1px solid #fcc;
          color: #c33;
          padding: 1rem;
          border-radius: 4px;
          margin-bottom: 1rem;
        }
      `}</style>
    </div>
  );
}

export default function Home() {
  return (
    <Suspense fallback={
      <div style={{ textAlign: 'center', padding: '2rem' }}>
        <p>Loading...</p>
      </div>
    }>
      <HomeContent />
    </Suspense>
  );
}

