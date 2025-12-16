'use client';

interface PathStep {
  from_artist: string;
  to_artist: string;
  track_id: string;
  track_name: string;
}

interface ComputeResult {
  source: { id: string; name: string };
  target: { id: string; name: string };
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

interface ArtistCardProps {
  artistName: string;
  artistId?: string;
  imageUrl?: string | null;
}

interface TrackCardProps {
  trackName: string;
  trackId?: string;
  coverArtUrl?: string | null;
}

function ArtistCard({ artistName, imageUrl }: ArtistCardProps) {
  // Default placeholder for artist image
  const defaultImage = 'data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iNjQiIGhlaWdodD0iNjQiIHhtbG5zPSJodHRwOi8vd3d3LnczLm9yZy8yMDAwL3N2ZyI+PGNpcmNsZSBjeD0iMzIiIGN5PSIzMiIgcj0iMzIiIGZpbGw9IiM5RTlFOUUiLz48dGV4dCB4PSI1MCUiIHk9IjUwJSIgZm9udC1zaXplPSIyNCIgZmlsbD0iI0ZGRiIgdGV4dC1hbmNob3I9Im1pZGRsZSIgZHk9Ii4zZW0iPkE8L3RleHQ+PC9zdmc+';
  
  return (
    <div className="artist-card">
      <div className="card-image-container">
        <img
          src={imageUrl || defaultImage}
          alt={artistName}
          className="card-image"
          onError={(e) => {
            // Fallback to placeholder on error
            if (e.currentTarget.src !== defaultImage) {
              e.currentTarget.src = defaultImage;
            }
          }}
        />
      </div>
      <div className="card-label">{artistName}</div>
      <style jsx>{`
        .artist-card {
          display: flex;
          flex-direction: column;
          align-items: center;
          min-width: 100px;
          max-width: 120px;
        }

        .card-image-container {
          width: 80px;
          height: 80px;
          border-radius: 50%;
          overflow: hidden;
          margin-bottom: 0.5rem;
          background: #f0f0f0;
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
        }
      `}</style>
    </div>
  );
}

function TrackCard({ trackName, coverArtUrl }: TrackCardProps) {
  // Default placeholder for track cover art
  const defaultCover = 'data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iNjQiIGhlaWdodD0iNjQiIHhtbG5zPSJodHRwOi8vd3d3LnczLm9yZy8yMDAwL3N2ZyI+PHJlY3Qgd2lkdGg9IjY0IiBoZWlnaHQ9IjY0IiBmaWxsPSIjOEU5RTlFIi8+PHRleHQgeD0iNTAlIiB5PSI1MCUiIGZvbnQtc2l6ZT0iMjAiIGZpbGw9IiNGRkYiIHRleHQtYW5jaG9yPSJtaWRkbGUiIGR5PSIuM2VtIj7wn5COPC90ZXh0Pjwvc3ZnPg==';
  
  return (
    <div className="track-card">
      <div className="card-image-container">
        <img
          src={coverArtUrl || defaultCover}
          alt={trackName}
          className="card-image"
          onError={(e) => {
            // Fallback to placeholder on error
            if (e.currentTarget.src !== defaultCover) {
              e.currentTarget.src = defaultCover;
            }
          }}
        />
      </div>
      <div className="card-label">{trackName}</div>
      <style jsx>{`
        .track-card {
          display: flex;
          flex-direction: column;
          align-items: center;
          min-width: 100px;
          max-width: 120px;
        }

        .card-image-container {
          width: 80px;
          height: 80px;
          border-radius: 8px;
          overflow: hidden;
          margin-bottom: 0.5rem;
          background: #f0f0f0;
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

  // Build the timeline: source artist -> (track -> artist) pairs -> target artist
  const timeline: Array<{ type: 'artist' | 'track'; name: string; id?: string; imageUrl?: string | null }> = [];

  // Add source artist
  timeline.push({
    type: 'artist',
    name: result.source.name,
    id: result.source.id,
  });

  // Add path steps: track -> artist pairs
  result.path.forEach((step) => {
    timeline.push({
      type: 'track',
      name: step.track_name,
      id: step.track_id,
    });
    timeline.push({
      type: 'artist',
      name: step.to_artist,
      id: undefined, // to_artist ID not in current JSON structure
    });
  });

  return (
    <div className="path-viewer">
      <div className="path-header">
        <h3 className="path-title">
          Path Found ({result.steps} step{result.steps !== 1 ? 's' : ''})
        </h3>
      </div>

      <div className="path-timeline">
        {timeline.map((item, index) => (
          <div key={index} className="timeline-item">
            {item.type === 'artist' ? (
              <ArtistCard
                artistName={item.name}
                artistId={item.id}
                imageUrl={item.imageUrl}
              />
            ) : (
              <TrackCard
                trackName={item.name}
                trackId={item.id}
                coverArtUrl={item.imageUrl}
              />
            )}
            {index < timeline.length - 1 && (
              <div className="arrow" aria-hidden="true">
                →
              </div>
            )}
          </div>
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
          flex-direction: column;
          gap: 1.5rem;
          max-height: 600px;
          overflow-y: auto;
          padding-right: 0.5rem;
        }

        .timeline-item {
          display: flex;
          align-items: center;
          gap: 1rem;
        }

        .arrow {
          font-size: 1.5rem;
          color: #1db954;
          margin-left: 0.5rem;
          flex-shrink: 0;
        }

        /* Scrollbar styling */
        .path-timeline::-webkit-scrollbar {
          width: 8px;
        }

        .path-timeline::-webkit-scrollbar-track {
          background: #f1f1f1;
          border-radius: 4px;
        }

        .path-timeline::-webkit-scrollbar-thumb {
          background: #1db954;
          border-radius: 4px;
        }

        .path-timeline::-webkit-scrollbar-thumb:hover {
          background: #1ed760;
        }

        /* Responsive: horizontal layout for shorter paths */
        @media (min-width: 768px) {
          .path-timeline {
            flex-direction: row;
            flex-wrap: wrap;
            max-height: none;
            overflow-y: visible;
            align-items: center;
            justify-content: flex-start;
          }

          .timeline-item {
            flex-direction: column;
            gap: 0.5rem;
          }

          .arrow {
            margin-left: 0;
            margin-top: 0.5rem;
            transform: rotate(90deg);
          }
        }
      `}</style>
    </div>
  );
}

