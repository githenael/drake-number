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

interface PathResultsProps {
  result: ComputeResult;
}

export default function PathResults({ result }: PathResultsProps) {
  return (
    <div className="path-results">
      <div className="results-header">
        <h2>Path Found! ({result.steps} step{result.steps !== 1 ? 's' : ''})</h2>
        <div className="stats">
          <div className="stat-item">
            <span className="stat-label">Duration:</span>
            <span className="stat-value">{result.stats.duration.toFixed(2)}s</span>
          </div>
          <div className="stat-item">
            <span className="stat-label">Nodes visited:</span>
            <span className="stat-value">{result.stats.nodes_visited}</span>
          </div>
          <div className="stat-item">
            <span className="stat-label">API calls:</span>
            <span className="stat-value">{result.stats.api_calls}</span>
          </div>
        </div>
      </div>

      <div className="path-visualization">
        <div className="path-step start">
          <div className="artist-name">{result.source.name}</div>
          <div className="step-label">Start</div>
        </div>

        {result.path.map((step, index) => (
          <div key={index} className="path-connection">
            <div className="connection-line">
              <div className="track-info">
                <span className="track-name">"{step.track_name}"</span>
              </div>
            </div>
            <div className="path-step">
              <div className="artist-name">{step.to_artist}</div>
              <div className="step-label">Step {index + 1}</div>
            </div>
          </div>
        ))}

        <div className="path-step end">
          <div className="artist-name">{result.target.name}</div>
          <div className="step-label">End</div>
        </div>
      </div>

      <div className="path-list">
        <h3>Full Path:</h3>
        <ol>
          {result.path.map((step, index) => (
            <li key={index}>
              <strong>{step.from_artist}</strong> → <strong>{step.to_artist}</strong>
              <br />
              <span className="track-link">via "{step.track_name}"</span>
            </li>
          ))}
        </ol>
      </div>

      <style jsx>{`
        .path-results {
          margin-top: 2rem;
          background: white;
          padding: 2rem;
          border-radius: 8px;
          box-shadow: 0 2px 4px rgba(0, 0, 0, 0.1);
        }

        .results-header {
          margin-bottom: 2rem;
          padding-bottom: 1rem;
          border-bottom: 2px solid #eee;
        }

        h2 {
          margin: 0 0 1rem 0;
          color: #1db954;
        }

        .stats {
          display: flex;
          gap: 2rem;
          flex-wrap: wrap;
        }

        .stat-item {
          display: flex;
          flex-direction: column;
        }

        .stat-label {
          font-size: 0.875rem;
          color: #666;
          margin-bottom: 0.25rem;
        }

        .stat-value {
          font-size: 1.25rem;
          font-weight: 600;
          color: #333;
        }

        .path-visualization {
          display: flex;
          align-items: center;
          flex-wrap: wrap;
          gap: 1rem;
          margin-bottom: 2rem;
          padding: 1rem;
          background: #f9f9f9;
          border-radius: 8px;
        }

        .path-step {
          display: flex;
          flex-direction: column;
          align-items: center;
          min-width: 120px;
          padding: 1rem;
          background: white;
          border-radius: 8px;
          box-shadow: 0 1px 3px rgba(0, 0, 0, 0.1);
        }

        .path-step.start {
          background: #e8f5e9;
        }

        .path-step.end {
          background: #fff3e0;
        }

        .artist-name {
          font-weight: 600;
          font-size: 1rem;
          margin-bottom: 0.5rem;
          text-align: center;
        }

        .step-label {
          font-size: 0.75rem;
          color: #666;
          text-transform: uppercase;
        }

        .path-connection {
          display: flex;
          align-items: center;
        }

        .connection-line {
          display: flex;
          align-items: center;
          position: relative;
        }

        .connection-line::after {
          content: '→';
          font-size: 1.5rem;
          color: #1db954;
          margin: 0 0.5rem;
        }

        .track-info {
          display: none;
        }

        .path-list {
          margin-top: 2rem;
          padding-top: 1rem;
          border-top: 1px solid #eee;
        }

        .path-list h3 {
          margin: 0 0 1rem 0;
        }

        .path-list ol {
          padding-left: 1.5rem;
        }

        .path-list li {
          margin-bottom: 1rem;
          line-height: 1.6;
        }

        .track-link {
          color: #1db954;
          font-style: italic;
        }
      `}</style>
    </div>
  );
}

