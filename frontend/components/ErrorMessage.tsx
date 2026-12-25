'use client';

import Coverage, { CoverageInfo } from './Coverage';

interface ErrorMessageProps {
  code?: string;
  message: string;
  details?: string;
  coverage?: CoverageInfo;
}

export default function ErrorMessage({ code, message, details, coverage }: ErrorMessageProps) {
  // Determine title and advice based on error code
  const getErrorConfig = () => {
    switch (code) {
      case 'ARTIST_NOT_FOUND':
        return {
          title: "We couldn't find that artist",
          suggestion: details || 'Pick an artist from the suggestions.',
        };
      case 'NO_PATH':
        return {
          title: coverage?.checked ? 'These two aren’t connected' : 'No route found yet',
          suggestion: details || '',
        };
      case 'RATE_LIMITED':
        return {
          title: 'Rate Limited',
          suggestion: details || message || 'Please try again later. Your inputs have been preserved.',
        };
      case 'COMPUTE_BUSY':
        return {
          title: 'Too many searches at once',
          suggestion: details || 'Please try again in a moment.',
        };
      case 'SERVER_ERROR':
        return {
          title: 'Server Error',
          suggestion: details || 'An error occurred on the server. Please try again.',
        };
      default:
        return {
          title: 'Error',
          suggestion: details || message,
        };
    }
  };

  const config = getErrorConfig();

  return (
    <div className="error-message" role="alert">
      <div className="error-header">
        <strong className="error-title">{config.title}</strong>
      </div>
      {message !== config.title && <p className="error-main-message">{message}</p>}
      {config.suggestion && config.suggestion !== message && (
        <p className="error-suggestion">{config.suggestion}</p>
      )}
      {code === 'NO_PATH' && coverage && <Coverage coverage={coverage} steps={0} />}
    </div>
  );
}

