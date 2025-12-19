'use client';

interface ErrorMessageProps {
  code?: string;
  message: string;
  details?: string;
}

export default function ErrorMessage({ code, message, details }: ErrorMessageProps) {
  // Determine icon and styling based on error code
  const getErrorConfig = () => {
    switch (code) {
      case 'NOT_FOUND':
        return {
          icon: '🔍',
          title: 'Artist Not Found',
          suggestion: details || 'Please select an artist from the dropdown suggestions.',
          color: '#f59e0b',
        };
      case 'NO_PATH':
        return {
          icon: '🔗',
          title: 'No Path Found',
          suggestion: details || 'Try widening the search or increasing max depth.',
          color: '#f59e0b',
        };
      case 'RATE_LIMITED':
        return {
          icon: '⏱️',
          title: 'Rate Limited',
          suggestion: details || message || 'Please try again later. Your inputs have been preserved.',
          color: '#ef4444',
        };
      case 'COMPUTE_BUSY':
        return {
          icon: '⏸️',
          title: 'Compute Busy',
          suggestion: details || 'A compute is already running. Wait or cancel the other tab.',
          color: '#f59e0b',
        };
      case 'SERVER_ERROR':
        return {
          icon: '⚠️',
          title: 'Server Error',
          suggestion: details || 'An error occurred on the server. Please try again.',
          color: '#ef4444',
        };
      default:
        return {
          icon: '❌',
          title: 'Error',
          suggestion: details || message,
          color: '#ef4444',
        };
    }
  };

  const config = getErrorConfig();

  return (
    <div className="error-message" role="alert">
      <div className="error-header">
        <span className="error-icon">{config.icon}</span>
        <strong className="error-title">{config.title}</strong>
      </div>
      <p className="error-main-message">{message}</p>
      {config.suggestion && config.suggestion !== message && (
        <p className="error-suggestion">{config.suggestion}</p>
      )}
      <style jsx>{`
        .error-message {
          background: #fef2f2;
          border: 1px solid #fecaca;
          border-left: 4px solid ${config.color};
          color: #991b1b;
          padding: 1.25rem;
          border-radius: 4px;
          margin-bottom: 1rem;
        }

        .error-header {
          display: flex;
          align-items: center;
          gap: 0.5rem;
          margin-bottom: 0.5rem;
        }

        .error-icon {
          font-size: 1.25rem;
        }

        .error-title {
          font-size: 1.1rem;
          color: ${config.color};
        }

        .error-main-message {
          margin: 0.5rem 0;
          font-weight: 500;
        }

        .error-suggestion {
          margin: 0.5rem 0 0 0;
          font-size: 0.9rem;
          color: #7f1d1d;
          font-style: italic;
        }
      `}</style>
    </div>
  );
}

