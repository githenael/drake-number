'use client';

import React from 'react';
import { lineColor } from '@/lib/lines';
import { creditsUrl } from '@/lib/proof';

/** How much two artists have worked together. */
export type Bond = 'strong' | 'some' | 'once';
const BONDS: Record<Bond, string> = { strong: 'Regular partners', some: 'More than one song', once: 'One song or a guest spot' };

interface PathStep {
  bond?: Bond;
  from_artist: string;
  to_artist: string;
  track_id: string;
  track_name: string;
  from_artist_image_url?: string | null;
  to_artist_image_url?: string | null;
}

interface ComputeResult {
  source: { id: string; name: string; image_url?: string | null };
  target: { id: string; name: string; image_url?: string | null };
  steps: number;
  path: PathStep[];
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
  bond?: Bond;
}

/** The stretch of line between two stops. */
function Arrow({ color }: { color: string }) {
  return <div className="arrow" style={{ '--c': color } as React.CSSProperties} aria-hidden="true" />;
}

/** "Dominic Fike" -> "DF" */
const initials = (name: string) => {
  const words = name.split(/\s+/).filter((w) => /[\p{L}\p{N}]/u.test(w));
  return (words.length > 1 ? words[0][0] + words[words.length - 1][0] : name.slice(0, 2)).toUpperCase();
};

function ArtistCard({ name, imageUrl }: { name: string; imageUrl: string | null }) {
  return (
    <div className="card artist-card">
      <div className="card-image-container">
        {imageUrl ? <img src={imageUrl} alt="" className="card-image" /> : <span aria-hidden="true">{initials(name)}</span>}
      </div>
      <div className="card-label">{name}</div>
    </div>
  );
}

function TrackCard({ trackName, trackId, bond, color }: { trackName: string; trackId?: string; bond?: Bond; color: string }) {
  const credits = creditsUrl(trackId);
  return (
    <div className="card track-card" style={{ '--c': color } as React.CSSProperties}>
      <div className="card-image-container" aria-hidden="true">
        <svg viewBox="0 0 24 24"><path d="M9 18V5.5l10-2V16" /><circle cx="6.5" cy="18" r="2.5" /><circle cx="16.5" cy="16" r="2.5" /></svg>
      </div>
      <div className="card-text">
      <div className="card-label">
        {credits ? <a href={credits} target="_blank" rel="noreferrer" title="See the credits on MusicBrainz">{trackName}</a> : trackName}
      </div>
      {bond && <div className="bond">{BONDS[bond]}</div>}
      </div>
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
    nodes.push({
      type: 'track',
      name: step.track_name,
      imageUrl: null,
      id: step.track_id,
      bond: step.bond,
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
      </div>

      <div className={`path-timeline ${result.steps > 3 ? 'tall' : 'wide'}`}>
        {nodes.map((node, index) => (
          <React.Fragment key={index}>
            {node.type === 'artist' ? (
              <ArtistCard name={node.name} imageUrl={node.imageUrl} />
            ) : (
              <TrackCard trackName={node.name} trackId={node.id} bond={node.bond} color={stepColor(index)} />
            )}
            {index < nodes.length - 1 && <Arrow color={stepColor(index + 1)} />}
          </React.Fragment>
        ))}
      </div>
    </div>
  );
}
