'use client';

import { useState } from 'react';
import ArtistSelector from '@/components/ArtistSelector';
import PathViewer from '@/components/PathViewer';
import ComputeProgress from '@/components/ComputeProgress';
import ErrorMessage from '@/components/ErrorMessage';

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

export default function Home() {
  const [sourceArtist, setSourceArtist] = useState<Artist | null>(null);
  const [targetArtist, setTargetArtist] = useState<Artist | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<{ code?: string; message: string; details?: string } | null>(null);
  const [result, setResult] = useState<ComputeResult | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    
    if (!sourceArtist || !targetArtist) {
      setError({ message: 'Please select both source and target artists' });
      return;
    }

    setIsLoading(true);
    setError(null);
    setResult(null);

    try {
      const apiUrl = getApiUrl();
      const response = await fetch(`${apiUrl}/api/compute`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          source: { id: sourceArtist.id, name: sourceArtist.name },
          target: { id: targetArtist.id, name: targetArtist.name },
          mode: 'widen', // Always use widen for best path (implicit, no UI toggle)
        }),
      });

      if (!response.ok) {
        const errorData = await response.json();
        // Extract standardized error structure
        setError({
          code: errorData.code,
          message: errorData.message || errorData.error || `HTTP error! status: ${response.status}`,
          details: errorData.details,
        });
        return;
      }

      const data = await response.json();
      setResult(data);
    } catch (err) {
      setError({
        message: err instanceof Error ? err.message : 'An unknown error occurred',
      });
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="container">
      <header>
        <h1>🎵 Drake Number</h1>
        <p className="subtitle">
          Find the shortest collaboration path between any two music artists
        </p>
      </header>

      <main>
        <form onSubmit={handleSubmit} className="search-form">
          <div className="form-group">
            <label htmlFor="source">Source Artist:</label>
            <ArtistSelector
              id="source"
              placeholder="Search for source artist..."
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
              onSelect={(artist) => {
                setTargetArtist(artist);
                setError(null);
              }}
            />
          </div>

          <button
            type="submit"
            disabled={isLoading || !sourceArtist || !targetArtist}
            className="submit-btn"
          >
            {isLoading ? '⏳ Computing...' : 'Find Path'}
          </button>
        </form>

        {isLoading && <ComputeProgress />}

        {error && !isLoading && (
          <ErrorMessage
            code={error.code}
            message={error.message}
            details={error.details}
          />
        )}

        {result && !isLoading && <PathViewer result={result} isLoading={false} />}
      </main>

      <style jsx>{`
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

