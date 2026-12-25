'use client';

import React, { useEffect } from 'react';
import { lineColor } from '@/lib/lines';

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

/** The stretch of line between two stops. */
function Arrow({ color }: { color: string }) {
  return <div className="arrow arrow-right" style={{ '--c': color } as React.CSSProperties} aria-hidden="true" />;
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
    </div>
  );
}

interface TrackCardProps {
  trackName: string;
  coverUrl: string | null;
  color: string;
}

function TrackCard({ trackName, coverUrl, color }: TrackCardProps) {
  // Gray skeleton placeholder (no emoji)
  const defaultCover = 'data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iODAiIGhlaWdodD0iODAiIHhtbG5zPSJodHRwOi8vd3d3LnczLm9yZy8yMDAwL3N2ZyI+PHJlY3Qgd2lkdGg9IjgwIiBoZWlnaHQ9IjgwIiBmaWxsPSIjRTBFMEUwIi8+PC9zdmc+';
  
  // Log warning if cover is missing (once per render)
  useEffect(() => {
    if (!coverUrl) {
      console.warn(`[PathViewer] Track "${trackName}" is missing cover_url`);
    }
  }, [trackName, coverUrl]);
  
  return (
    <div className="card track-card" style={{ '--c': color } as React.CSSProperties}>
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

  // Nodes go artist, song, artist, song... Each song and the line on both sides of it share a color.
  const stepColor = (node: number) => lineColor(Math.floor((node - 1) / 2));

  return (
    <div className="path-viewer">
      <div className="path-header">
        <h3 className="path-title">
          Path Found ({result.steps} step{result.steps !== 1 ? 's' : ''})
        </h3>
        {(result as { shorter_route_from_cache?: boolean }).shorter_route_from_cache && (
          <p className="path-note">Shorter than Spotify alone gave us: this route uses songs we already had.</p>
        )}
      </div>

      <div className="path-timeline layout-horizontal">
        {nodes.map((node, index) => (
          <React.Fragment key={index}>
            {node.type === 'artist' ? (
              <ArtistCard name={node.name} imageUrl={node.imageUrl} />
            ) : (
              <TrackCard trackName={node.name} coverUrl={node.imageUrl} color={stepColor(index)} />
            )}
            {index < nodes.length - 1 && <Arrow color={stepColor(index + 1)} />}
          </React.Fragment>
        ))}
      </div>
    </div>
  );
}
