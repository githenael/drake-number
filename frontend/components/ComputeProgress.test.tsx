import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import ComputeProgress from './ComputeProgress';

// Mock timers
jest.useFakeTimers();

describe('ComputeProgress', () => {
  test('renders default progress text when no phase info', () => {
    render(<ComputeProgress />);
    
    expect(screen.getByText(/Finding best path/)).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveAttribute('aria-live', 'polite');
  });

  test('cycles through progress messages', async () => {
    render(<ComputeProgress />);
    
    // Initially shows first message
    expect(screen.getByText(/Finding best path/)).toBeInTheDocument();
    
    // After 2 seconds, should show next message
    jest.advanceTimersByTime(2000);
    await waitFor(() => {
      expect(screen.getByText(/Searching collaborations/)).toBeInTheDocument();
    });
  });

  test('shows elapsed time counter', async () => {
    render(<ComputeProgress />);
    
    // After 1 second, should show elapsed time
    jest.advanceTimersByTime(1000);
    await waitFor(() => {
      expect(screen.getByText(/\(1s\)/)).toBeInTheDocument();
    });
    
    // After 5 seconds, should show 5s
    jest.advanceTimersByTime(4000);
    await waitFor(() => {
      expect(screen.getByText(/\(5s\)/)).toBeInTheDocument();
    });
  });

  test('renders phase-specific text when phase info provided (overrides cycling)', () => {
    render(<ComputeProgress currentPhase={1} totalPhases={3} />);
    
    expect(screen.getByText('Searching Phase 1 of 3...')).toBeInTheDocument();
    
    // Phase text should not cycle
    jest.advanceTimersByTime(2000);
    expect(screen.getByText('Searching Phase 1 of 3...')).toBeInTheDocument();
  });

  test('renders single phase text correctly', () => {
    render(<ComputeProgress currentPhase={1} totalPhases={1} />);
    
    expect(screen.getByText('Searching Phase 1...')).toBeInTheDocument();
  });

  test('renders spinner element', () => {
    const { container } = render(<ComputeProgress />);
    
    const spinner = container.querySelector('.spinner');
    expect(spinner).toBeInTheDocument();
    
    const svg = spinner?.querySelector('svg');
    expect(svg).toBeInTheDocument();
  });

  test('has proper accessibility attributes', () => {
    render(<ComputeProgress />);
    
    const status = screen.getByRole('status');
    expect(status).toHaveAttribute('aria-live', 'polite');
    
    // Spinner should be hidden from screen readers
    const spinner = status.querySelector('.spinner');
    expect(spinner).toHaveAttribute('aria-hidden', 'true');
  });
});

