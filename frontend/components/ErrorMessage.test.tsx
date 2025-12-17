import React from 'react';
import { render, screen } from '@testing-library/react';
import '@testing-library/jest-dom';
import ErrorMessage from './ErrorMessage';

describe('ErrorMessage', () => {
  test('renders NOT_FOUND error with correct message and suggestion', () => {
    render(
      <ErrorMessage
        code="NOT_FOUND"
        message="No artist found matching 'Unknown Artist'"
        details="Please select an artist from the dropdown suggestions."
      />
    );

    expect(screen.getByText('Artist Not Found')).toBeInTheDocument();
    expect(screen.getByText(/No artist found matching/)).toBeInTheDocument();
    expect(screen.getByText(/Please select an artist from the dropdown/)).toBeInTheDocument();
  });

  test('renders NO_PATH error with correct message and suggestion', () => {
    render(
      <ErrorMessage
        code="NO_PATH"
        message="No path found between artists"
        details="Try widening the search or increasing max depth."
      />
    );

    expect(screen.getByText('No Path Found')).toBeInTheDocument();
    expect(screen.getByText('No path found between artists')).toBeInTheDocument();
    expect(screen.getByText(/Try widening the search/)).toBeInTheDocument();
  });

  test('renders RATE_LIMITED error with correct message', () => {
    render(
      <ErrorMessage
        code="RATE_LIMITED"
        message="Rate limited by Spotify"
        details="Please try again later. Your inputs have been preserved."
      />
    );

    expect(screen.getByText('Rate Limited')).toBeInTheDocument();
    expect(screen.getByText('Rate limited by Spotify')).toBeInTheDocument();
    expect(screen.getByText(/Please try again later/)).toBeInTheDocument();
  });

  test('renders SERVER_ERROR error with correct message', () => {
    render(
      <ErrorMessage
        code="SERVER_ERROR"
        message="Internal server error"
        details="An unexpected error occurred."
      />
    );

    expect(screen.getByText('Server Error')).toBeInTheDocument();
    expect(screen.getByText('Internal server error')).toBeInTheDocument();
    expect(screen.getByText('An unexpected error occurred.')).toBeInTheDocument();
  });

  test('renders default error for unknown code', () => {
    render(
      <ErrorMessage
        code="UNKNOWN_CODE"
        message="Something went wrong"
        details="Additional details here"
      />
    );

    expect(screen.getByText('Error')).toBeInTheDocument();
    expect(screen.getByText('Something went wrong')).toBeInTheDocument();
  });

  test('renders error without code', () => {
    render(
      <ErrorMessage
        message="Generic error message"
      />
    );

    expect(screen.getByText('Error')).toBeInTheDocument();
    expect(screen.getByText('Generic error message')).toBeInTheDocument();
  });

  test('has proper accessibility attributes', () => {
    const { container } = render(
      <ErrorMessage code="SERVER_ERROR" message="Error occurred" />
    );

    const alert = container.querySelector('[role="alert"]');
    expect(alert).toBeInTheDocument();
  });
});

