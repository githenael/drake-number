'use client';

interface ErrorMessageProps {
  code?: string;
  message: string;
  details?: string;
}

export default function ErrorMessage({ code, message, details }: ErrorMessageProps) {
  // Determine title and advice based on error code
  const getErrorConfig = () => {
    switch (code) {
      case 'NOT_FOUND':
        return {
          title: 'Artist Not Found',
          suggestion: details || 'Please select an artist from the dropdown suggestions.',
        };
      case 'NO_PATH':
        return {
          title: 'No Path Found',
          suggestion: details || 'Try widening the search or increasing max depth.',
        };
      case 'RATE_LIMITED':
        return {
          title: 'Rate Limited',
          suggestion: details || message || 'Please try again later. Your inputs have been preserved.',
        };
      case 'COMPUTE_BUSY':
        return {
          title: 'Compute Busy',
          suggestion: details || 'A compute is already running. Wait or cancel the other tab.',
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
      <p className="error-main-message">{message}</p>
      {config.suggestion && config.suggestion !== message && (
        <p className="error-suggestion">{config.suggestion}</p>
      )}
    </div>
  );
}

