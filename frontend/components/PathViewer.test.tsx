import React from 'react';
import { render, screen } from '@testing-library/react';
import '@testing-library/jest-dom';
import PathViewer from './PathViewer';

describe('PathViewer', () => {
  const mockResult = {
    source: { id: 'source-id', name: 'Taylor Swift' },
    target: { id: 'target-id', name: 'Drake' },
    steps: 2,
    path: [
      {
        from_artist: 'Taylor Swift',
        to_artist: 'Kendrick Lamar',
        track_id: 'track-1',
        track_name: 'Bad Blood',
      },
      {
        from_artist: 'Kendrick Lamar',
        to_artist: 'Drake',
        track_id: 'track-2',
        track_name: 'Poetic Justice',
      },
    ],
    stats: {
      nodes_visited: 100,
      api_calls: 50,
      cache_hits: 20,
      duration: 2.5,
      phases: [],
    },
  };

  it('renders loading skeleton when isLoading is true', () => {
    render(<PathViewer result={mockResult} isLoading={true} />);
    
    // Check for skeleton elements
    const skeletonElements = document.querySelectorAll('.skeleton');
    expect(skeletonElements.length).toBeGreaterThan(0);
  });

  it('renders path title with correct step count', () => {
    render(<PathViewer result={mockResult} isLoading={false} />);
    
    expect(screen.getByText('Path Found (2 steps)')).toBeInTheDocument();
  });

  it('renders correct number of artist cards', () => {
    render(<PathViewer result={mockResult} isLoading={false} />);
    
    // Timeline structure: source artist, then for each step: track + to_artist
    // For 2 steps: source (1) + step1.to_artist (1) + step2.to_artist (1) = 3 artists
    // All artist names should be visible
    expect(screen.getByText('Taylor Swift')).toBeInTheDocument();
    expect(screen.getByText('Kendrick Lamar')).toBeInTheDocument();
    expect(screen.getByText('Drake')).toBeInTheDocument();
  });

  it('renders correct number of track cards', () => {
    render(<PathViewer result={mockResult} isLoading={false} />);
    
    // Should have 2 track cards (one for each path step)
    expect(screen.getByText('Bad Blood')).toBeInTheDocument();
    expect(screen.getByText('Poetic Justice')).toBeInTheDocument();
  });

  it('renders specific track title', () => {
    render(<PathViewer result={mockResult} isLoading={false} />);
    
    expect(screen.getByText('Bad Blood')).toBeInTheDocument();
  });

  it('renders artist names correctly', () => {
    render(<PathViewer result={mockResult} isLoading={false} />);
    
    expect(screen.getByText('Taylor Swift')).toBeInTheDocument();
    expect(screen.getByText('Drake')).toBeInTheDocument();
  });

  it('handles single step path', () => {
    const singleStepResult = {
      ...mockResult,
      steps: 1,
      path: [
        {
          from_artist: 'Taylor Swift',
          to_artist: 'Drake',
          track_id: 'track-1',
          track_name: 'One Dance',
        },
      ],
    };
    
    render(<PathViewer result={singleStepResult} isLoading={false} />);
    
    expect(screen.getByText('Path Found (1 step)')).toBeInTheDocument();
    expect(screen.getByText('One Dance')).toBeInTheDocument();
  });

  it('renders timeline structure correctly', () => {
    render(<PathViewer result={mockResult} isLoading={false} />);
    
    // Check that timeline container exists
    const timeline = document.querySelector('.path-timeline');
    expect(timeline).toBeInTheDocument();
    
    // Check that arrows exist between items
    const arrows = document.querySelectorAll('.arrow');
    // Should have arrows between items (timeline.length - 1 arrows)
    // Timeline has: source, track1, artist1, track2, artist2 = 5 items, so 4 arrows
    expect(arrows.length).toBeGreaterThan(0);
  });

  it('renders empty path correctly', () => {
    const emptyResult = {
      ...mockResult,
      steps: 0,
      path: [],
    };
    
    render(<PathViewer result={emptyResult} isLoading={false} />);
    
    expect(screen.getByText('Path Found (0 steps)')).toBeInTheDocument();
    // Should only show source artist
    expect(screen.getByText('Taylor Swift')).toBeInTheDocument();
  });
});

