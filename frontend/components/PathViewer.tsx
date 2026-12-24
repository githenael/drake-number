'use client';

import React, { useEffect } from 'react';

interface PathStep {
  from_artist: string;
  to_artist: string;
  track_id: string;
  track_name: string;
  track_cover_url?: string | null;
  cover_url?: string | null; // Alternative field name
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

interface PathViewerProps {
  result: ComputeResult;
  isLoading?: boolean;
}

interface Node {
  type: 'artist' | 'track';
  name: string;
  imageUrl: string | null;
  id?: string;
}

interface ArrowProps {
  direction: 'right' | 'down';
}

function Arrow({ direction }: ArrowProps) {
  const isHorizontal = direction === 'right';
  // Right arrow: points right (M6 9l6 6 6-6 creates a right-pointing chevron)
  // Down arrow: points down (M9 6l6 6-6 6 creates a down-pointing chevron)
  return (
    <div className={`arrow arrow-${direction}`} aria-hidden="true">
      <svg
        width="24"
        height="24"
        viewBox="0 0 24 24"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
      >
        <path
          d={isHorizontal ? "M9 9l6 3l-6 3" : "M9 6l6 6-6 6"}
          stroke="#1db954"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
      <style jsx>{`
        .arrow {
          display: flex;
          align-items: center;
          justify-content: center;
          flex-shrink: 0;
        }
        .arrow-right {
          width: 32px;
          height: 32px;
          flex-shrink: 0;
        }
        .arrow-down {
          width: 32px;
          height: 32px;
          flex-shrink: 0;
        }
      `}</style>
    </div>
  );
}

interface ArtistCardProps {
  name: string;
  imageUrl: string | null;
}

function ArtistCard({ name, imageUrl }: ArtistCardProps) {
  const defaultImage = 'data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iNjQiIGhlaWdodD0iNjQiIHhtbG5zPSJodHRwOi8vd3d3LnczLm9yZy8yMDAwL3N2ZyI+PGNpcmNsZSBjeD0iMzIiIGN5PSIzMiIgcj0iMzIiIGZpbGw9IiM5RTlFOUUiLz48dGV4dCB4PSI1MCUiIHk9IjUwJSIgZm9udC1zaXplPSIyNCIgZmlsbD0iI0ZGRiIgdGV4dC1hbmNob3I9Im1pZGRsZSIgZHk9Ii4zZW0iPkE8L3RleHQ+PC9zdmc+';
  
  return (
    <div className="card artist-card">
      <div className="card-image-container">
        <img
          src={imageUrl || defaultImage}
          alt={name}
          className="card-image"
          onError={(e) => {
            if (e.currentTarget.src !== defaultImage) {
              e.currentTarget.src = defaultImage;
            }
          }}
        />
      </div>
      <div className="card-label">{name}</div>
      <style jsx>{`
        .card {
          display: flex;
          flex-direction: column;
          align-items: center;
          width: 120px;
          flex-shrink: 0;
        }

        .card-image-container {
          width: 80px;
          height: 80px;
          border-radius: 50%;
          overflow: hidden;
          margin-bottom: 0.5rem;
          background: #e0e0e0;
          display: flex;
          align-items: center;
          justify-content: center;
        }

        .card-image {
          width: 100%;
          height: 100%;
          object-fit: cover;
        }

        .card-label {
          font-size: 0.875rem;
          font-weight: 500;
          text-align: center;
          color: #333;
          word-break: break-word;
          width: 100%;
          overflow: hidden;
          text-overflow: ellipsis;
          display: -webkit-box;
          -webkit-line-clamp: 2;
          -webkit-box-orient: vertical;
          line-height: 1.3;
          max-height: 2.6em;
        }
      `}</style>
    </div>
  );
}

interface TrackCardProps {
  trackName: string;
  coverUrl: string | null;
}

function TrackCard({ trackName, coverUrl }: TrackCardProps) {
  // Gray skeleton placeholder (no emoji)
  const defaultCover = 'data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iODAiIGhlaWdodD0iODAiIHhtbG5zPSJodHRwOi8vd3d3LnczLm9yZy8yMDAwL3N2ZyI+PHJlY3Qgd2lkdGg9IjgwIiBoZWlnaHQ9IjgwIiBmaWxsPSIjRTBFMEUwIi8+PC9zdmc+';
  
  // Log warning if cover is missing (once per render)
  useEffect(() => {
    if (!coverUrl) {
      console.warn(`[PathViewer] Track "${trackName}" is missing cover_url`);
    }
  }, [trackName, coverUrl]);
  
  return (
    <div className="card track-card">
      <div className="card-image-container">
        <img
          src={coverUrl || defaultCover}
          alt={trackName}
          className="card-image"
          onError={(e) => {
            if (e.currentTarget.src !== defaultCover) {
              e.currentTarget.src = defaultCover;
            }
          }}
        />
      </div>
      <div className="card-label">{trackName}</div>
      <style jsx>{`
        .card-label {
          font-size: 0.875rem;
          font-weight: 500;
          text-align: center;
          color: #333;
          width: 100%;
          overflow: hidden;
          text-overflow: ellipsis;
          display: -webkit-box;
          -webkit-line-clamp: 2;
          -webkit-box-orient: vertical;
          line-height: 1.3;
          max-height: 2.6em;
        }

        .card-image-container {
          width: 80px;
          height: 80px;
          border-radius: 8px;
          overflow: hidden;
          margin-bottom: 0.5rem;
          background: #e0e0e0;
          display: flex;
          align-items: center;
          justify-content: center;
        }

        .card-image {
          width: 100%;
          height: 100%;
          object-fit: cover;
        }
      `}</style>
    </div>
  );
}

function PathSkeleton() {
  return (
    <div className="path-viewer skeleton">
      <div className="skeleton-header">
        <div className="skeleton-title"></div>
      </div>
      <div className="path-timeline">
        {[1, 2, 3].map((i) => (
          <div key={i} className="skeleton-item-group">
            <div className="skeleton-card skeleton-artist"></div>
            <div className="skeleton-arrow"></div>
            <div className="skeleton-card skeleton-track"></div>
            <div className="skeleton-arrow"></div>
          </div>
        ))}
        <div className="skeleton-card skeleton-artist"></div>
      </div>
      <style jsx>{`
        .skeleton {
          animation: pulse 1.5s ease-in-out infinite;
        }

        @keyframes pulse {
          0%, 100% {
            opacity: 1;
          }
          50% {
            opacity: 0.5;
          }
        }

        .skeleton-header {
          margin-bottom: 2rem;
        }

        .skeleton-title {
          width: 200px;
          height: 32px;
          background: #e0e0e0;
          border-radius: 4px;
        }

        .skeleton-item-group {
          display: flex;
          align-items: center;
          gap: 1rem;
          margin-bottom: 1.5rem;
        }

        .skeleton-card {
          width: 100px;
          height: 100px;
          background: #e0e0e0;
          border-radius: 8px;
        }

        .skeleton-artist {
          border-radius: 50%;
        }

        .skeleton-arrow {
          width: 24px;
          height: 2px;
          background: #e0e0e0;
        }
      `}</style>
    </div>
  );
}

export default function PathViewer({ result, isLoading = false }: PathViewerProps) {
  if (isLoading) {
    return <PathSkeleton />;
  }

  // Build nodes array: source artist -> (track -> artist) pairs
  const nodes: Node[] = [];

  // Add source artist
  nodes.push({
    type: 'artist',
    name: result.source.name,
    imageUrl: result.source.image_url || null,
    id: result.source.id,
  });

  // Add path steps: track -> artist pairs
  result.path.forEach((step) => {
    // Use cover_url (primary) or track_cover_url (backward compatibility)
    const coverUrl = step.cover_url ?? step.track_cover_url ?? null;
    
    // Debug log in development
    if (process.env.NODE_ENV === 'development' && !coverUrl) {
      console.warn(`[PathViewer] Track "${step.track_name}" missing cover_url. Step keys:`, Object.keys(step));
    }
    
    nodes.push({
      type: 'track',
      name: step.track_name,
      imageUrl: coverUrl,
      id: step.track_id,
    });
    
    nodes.push({
      type: 'artist',
      name: step.to_artist,
      imageUrl: step.to_artist_image_url || null,
    });
  });

  // Always use horizontal layout with scrolling for long paths
  const arrowDirection: 'right' | 'down' = 'right';

  return (
    <div className="path-viewer">
      <div className="path-header">
        <h3 className="path-title">
          Path Found ({result.steps} step{result.steps !== 1 ? 's' : ''})
        </h3>
        {(result as { shorter_route_from_cache?: boolean }).shorter_route_from_cache && (
          <p className="path-note">Shorter than a fresh search found: game players discovered this route.</p>
        )}
      </div>

      <div className="path-timeline layout-horizontal">
        {nodes.map((node, index) => (
          <React.Fragment key={index}>
            {node.type === 'artist' ? (
              <ArtistCard name={node.name} imageUrl={node.imageUrl} />
            ) : (
              <TrackCard trackName={node.name} coverUrl={node.imageUrl} />
            )}
            {index < nodes.length - 1 && <Arrow direction={arrowDirection} />}
          </React.Fragment>
        ))}
      </div>

      <style jsx>{`
        .path-viewer {
          margin-top: 2rem;
          background: white;
          padding: 2rem;
          border-radius: 8px;
          box-shadow: 0 2px 4px rgba(0, 0, 0, 0.1);
        }

        .path-header {
          margin-bottom: 2rem;
          padding-bottom: 1rem;
          border-bottom: 2px solid #eee;
        }

        .path-title {
          margin: 0;
          font-size: 1.5rem;
          color: #1db954;
        }

        .path-timeline {
          display: flex;
          align-items: center;
          gap: 1rem;
        }

        .path-timeline.layout-horizontal {
          flex-direction: row;
          flex-wrap: nowrap;
          overflow-x: auto;
          padding-bottom: 0.5rem;
          align-items: center;
        }


        /* Scrollbar styling for horizontal layout */
        .path-timeline.layout-horizontal::-webkit-scrollbar {
          height: 8px;
        }

        .path-timeline.layout-horizontal::-webkit-scrollbar-track {
          background: #f1f1f1;
          border-radius: 4px;
        }

        .path-timeline.layout-horizontal::-webkit-scrollbar-thumb {
          background: #1db954;
          border-radius: 4px;
        }

        .path-timeline.layout-horizontal::-webkit-scrollbar-thumb:hover {
          background: #1ed760;
        }
      `}</style>
    </div>
  );
}
