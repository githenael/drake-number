import React from 'react';
import { render, screen } from '@testing-library/react';
import '@testing-library/jest-dom';
import PathViewer from './PathViewer';

// Mock console.warn to test logging
const consoleWarnSpy = jest.spyOn(console, 'warn').mockImplementation(() => {});

describe('PathViewer', () => {
  beforeEach(() => {
    consoleWarnSpy.mockClear();
  });

  afterAll(() => {
    consoleWarnSpy.mockRestore();
  });

  const mockResult2Steps = {
    source: { id: 'source-id', name: 'Taylor Swift', image_url: 'https://example.com/taylor.jpg' },
    target: { id: 'target-id', name: 'Drake', image_url: 'https://example.com/drake.jpg' },
    steps: 2,
    path: [
      {
        from_artist: 'Taylor Swift',
        to_artist: 'Kendrick Lamar',
        track_id: 'track-1',
        track_name: 'Bad Blood',
        track_cover_url: 'https://example.com/badblood.jpg',
        from_artist_image_url: 'https://example.com/taylor.jpg',
        to_artist_image_url: 'https://example.com/kendrick.jpg',
      },
      {
        from_artist: 'Kendrick Lamar',
        to_artist: 'Drake',
        track_id: 'track-2',
        track_name: 'Poetic Justice',
        track_cover_url: 'https://example.com/poetic.jpg',
        from_artist_image_url: 'https://example.com/kendrick.jpg',
        to_artist_image_url: 'https://example.com/drake.jpg',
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

  const mockResult6Steps = {
    source: { id: 'source-id', name: 'Artist A', image_url: 'https://example.com/a.jpg' },
    target: { id: 'target-id', name: 'Artist G', image_url: 'https://example.com/g.jpg' },
    steps: 6,
    path: Array.from({ length: 6 }, (_, i) => ({
      from_artist: `Artist ${String.fromCharCode(65 + i)}`,
      to_artist: `Artist ${String.fromCharCode(66 + i)}`,
      track_id: `track-${i + 1}`,
      track_name: `Track ${i + 1}`,
      track_cover_url: `https://example.com/track${i + 1}.jpg`,
    })),
    stats: {
      nodes_visited: 200,
      api_calls: 100,
      cache_hits: 40,
      duration: 5.0,
      phases: [],
    },
  };

  it('renders loading skeleton when isLoading is true', () => {
    render(<PathViewer result={mockResult2Steps} isLoading={true} />);
    
    const skeletonElements = document.querySelectorAll('.skeleton');
    expect(skeletonElements.length).toBeGreaterThan(0);
  });

  it('renders path title with correct step count', () => {
    render(<PathViewer result={mockResult2Steps} isLoading={false} />);
    
    expect(screen.getByText('Path Found (2 steps)')).toBeInTheDocument();
  });


  it('renders correct number of arrows = nodes - 1', () => {
    render(<PathViewer result={mockResult2Steps} isLoading={false} />);
    
    // 2 steps = source + track + artist + track + artist = 5 nodes, so 4 arrows
    // Actually: source + (track + artist) * 2 = 1 + 4 = 5 nodes, so 4 arrows
    const arrows = document.querySelectorAll('.arrow');
    expect(arrows.length).toBe(4);
  });

  it('uses horizontal layout (right arrows) for paths ≤ 4 steps', () => {
    render(<PathViewer result={mockResult2Steps} isLoading={false} />);
    
    const timeline = document.querySelector('.path-timeline');
    expect(timeline).toHaveClass('layout-horizontal');
    
    const arrows = document.querySelectorAll('.arrow-right');
    expect(arrows.length).toBe(4);
  });

  it('keeps the horizontal layout, which scrolls, for paths > 4 steps', () => {
    render(<PathViewer result={mockResult6Steps} isLoading={false} />);
    
    const timeline = document.querySelector('.path-timeline');
    expect(timeline).toHaveClass('layout-horizontal');
    
    const arrows = document.querySelectorAll('.arrow-right');
    // 6 steps = source + (track + artist) * 6 = 1 + 12 = 13 nodes, so 12 arrows
    expect(arrows.length).toBe(12);
  });



  it('renders specific track title', () => {
    render(<PathViewer result={mockResult2Steps} isLoading={false} />);
    
    expect(screen.getByText('Bad Blood')).toBeInTheDocument();
  });

  it('renders artist names correctly', () => {
    render(<PathViewer result={mockResult2Steps} isLoading={false} />);
    
    expect(screen.getByText('Taylor Swift')).toBeInTheDocument();
    expect(screen.getByText('Drake')).toBeInTheDocument();
    expect(screen.getByText('Kendrick Lamar')).toBeInTheDocument();
  });

  it('handles single step path', () => {
    const singleStepResult = {
      ...mockResult2Steps,
      steps: 1,
      path: [
        {
          from_artist: 'Taylor Swift',
          to_artist: 'Drake',
          track_id: 'track-1',
          track_name: 'One Dance',
          track_cover_url: 'https://example.com/onedance.jpg',
        },
      ],
    };
    
    render(<PathViewer result={singleStepResult} isLoading={false} />);
    
    expect(screen.getByText('Path Found (1 step)')).toBeInTheDocument();
    expect(screen.getByText('One Dance')).toBeInTheDocument();
    
    // 1 step = source + track + artist = 3 nodes, so 2 arrows (horizontal layout)
    const timeline = document.querySelector('.path-timeline');
    expect(timeline).toHaveClass('layout-horizontal');
    const arrows = document.querySelectorAll('.arrow');
    expect(arrows.length).toBe(2);
  });

  it('renders empty path correctly', () => {
    const emptyResult = {
      ...mockResult2Steps,
      steps: 0,
      path: [],
    };
    
    render(<PathViewer result={emptyResult} isLoading={false} />);
    
    expect(screen.getByText('Path Found (0 steps)')).toBeInTheDocument();
    // Should only show source artist, no arrows
    expect(screen.getByText('Taylor Swift')).toBeInTheDocument();
    const arrows = document.querySelectorAll('.arrow');
    expect(arrows.length).toBe(0);
  });


  it('stands in initials for artists without a photo', () => {
    const result = {
      source: { id: 'a', name: 'Dominic Fike' },
      target: { id: 'b', name: 'JENNIE' },
      steps: 1,
      path: [{ from_artist: 'Dominic Fike', to_artist: 'JENNIE', track_id: 't', track_name: 'Love Hangover' }],
    };
    render(<PathViewer result={result} />);
    expect(screen.getByText('DF')).toBeInTheDocument();
    expect(screen.getByText('JE')).toBeInTheDocument();
    expect(screen.getByText('Love Hangover')).toBeInTheDocument();
  });
});
