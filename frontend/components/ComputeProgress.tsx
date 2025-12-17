'use client';

interface ComputeProgressProps {
  currentPhase?: number;
  totalPhases?: number;
}

export default function ComputeProgress({ currentPhase, totalPhases }: ComputeProgressProps) {
  const progressText = currentPhase && totalPhases
    ? `Searching Phase ${currentPhase}${totalPhases > 1 ? ` of ${totalPhases}` : ''}...`
    : 'Finding best path...';

  return (
    <div className="compute-progress" role="status" aria-live="polite">
      <div className="spinner" aria-hidden="true">
        <svg
          width="24"
          height="24"
          viewBox="0 0 24 24"
          fill="none"
          xmlns="http://www.w3.org/2000/svg"
        >
          <circle
            cx="12"
            cy="12"
            r="10"
            stroke="#1db954"
            strokeWidth="2"
            strokeLinecap="round"
            strokeDasharray="31.416"
            strokeDashoffset="31.416"
            opacity="0.3"
          />
          <circle
            cx="12"
            cy="12"
            r="10"
            stroke="#1db954"
            strokeWidth="2"
            strokeLinecap="round"
            strokeDasharray="31.416"
            strokeDashoffset="23.562"
          >
            <animateTransform
              attributeName="transform"
              type="rotate"
              from="0 12 12"
              to="360 12 12"
              dur="1s"
              repeatCount="indefinite"
            />
          </circle>
        </svg>
      </div>
      <p className="progress-text">{progressText}</p>
      <style jsx>{`
        .compute-progress {
          display: flex;
          flex-direction: column;
          align-items: center;
          justify-content: center;
          padding: 3rem 2rem;
          background: white;
          border-radius: 8px;
          box-shadow: 0 2px 4px rgba(0, 0, 0, 0.1);
          margin-top: 2rem;
        }

        .spinner {
          margin-bottom: 1rem;
        }

        .progress-text {
          margin: 0;
          font-size: 1rem;
          color: #666;
          font-weight: 500;
        }
      `}</style>
    </div>
  );
}

