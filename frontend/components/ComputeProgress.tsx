'use client';

import { useState, useEffect } from 'react';

interface ComputeProgressProps {
  currentPhase?: number;
  totalPhases?: number;
}

const PROGRESS_MESSAGES = [
  'Finding best path...',
  'Searching collaborations...',
  'Analyzing connections...',
  'Exploring artist networks...',
  'Discovering shared tracks...',
  'Mapping connections...',
];

export default function ComputeProgress({ currentPhase, totalPhases }: ComputeProgressProps) {
  const [messageIndex, setMessageIndex] = useState(0);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);

  // Rotate through progress messages every 2 seconds
  useEffect(() => {
    const interval = setInterval(() => {
      setMessageIndex((prev) => (prev + 1) % PROGRESS_MESSAGES.length);
    }, 2000);
    return () => clearInterval(interval);
  }, []);

  // Update elapsed time every second
  useEffect(() => {
    const timer = setInterval(() => {
      setElapsedSeconds((prev) => prev + 1);
    }, 1000);
    return () => clearInterval(timer);
  }, []);

  const progressText = currentPhase && totalPhases
    ? `Searching Phase ${currentPhase}${totalPhases > 1 ? ` of ${totalPhases}` : ''}...`
    : PROGRESS_MESSAGES[messageIndex];

  return (
    <div className="compute-progress" role="status" aria-live="polite">
      <div className="spinner" aria-hidden="true">
        <svg
          width="40"
          height="40"
          viewBox="0 0 40 40"
          fill="none"
          xmlns="http://www.w3.org/2000/svg"
        >
          <circle
            cx="20"
            cy="20"
            r="18"
            stroke="#e0e0e0"
            strokeWidth="4"
            strokeLinecap="round"
          />
          <circle
            cx="20"
            cy="20"
            r="18"
            stroke="#1db954"
            strokeWidth="4"
            strokeLinecap="round"
            strokeDasharray="113"
            strokeDashoffset="85"
            transform="rotate(-90 20 20)"
          >
            <animateTransform
              attributeName="transform"
              type="rotate"
              from="0 20 20"
              to="360 20 20"
              dur="1s"
              repeatCount="indefinite"
            />
          </circle>
        </svg>
      </div>
      <p className="progress-text">
        {progressText}
        {elapsedSeconds > 0 && (
          <span className="elapsed-time"> ({elapsedSeconds}s)</span>
        )}
      </p>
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
          margin-bottom: 1.5rem;
          display: flex;
          align-items: center;
          justify-content: center;
        }

        .progress-text {
          margin: 0;
          font-size: 1rem;
          color: #666;
          font-weight: 500;
          text-align: center;
        }

        .elapsed-time {
          color: #999;
          font-size: 0.9em;
          margin-left: 0.5rem;
        }
      `}</style>
    </div>
  );
}

