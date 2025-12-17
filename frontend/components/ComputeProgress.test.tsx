import React from 'react';
import { render, screen } from '@testing-library/react';
import '@testing-library/jest-dom';
import ComputeProgress from './ComputeProgress';

describe('ComputeProgress', () => {
  test('renders default progress text when no phase info', () => {
    render(<ComputeProgress />);
    
    expect(screen.getByText('Finding best path...')).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveAttribute('aria-live', 'polite');
  });

  test('renders phase-specific text when phase info provided', () => {
    render(<ComputeProgress currentPhase={1} totalPhases={3} />);
    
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

