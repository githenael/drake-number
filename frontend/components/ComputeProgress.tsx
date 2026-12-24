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
        <svg viewBox="0 0 144 28" fill="none" xmlns="http://www.w3.org/2000/svg">
          <path d="M14 14H130" stroke="var(--rule)" strokeWidth="8" />
          <path d="M14 14H130" stroke="var(--line-1)" strokeWidth="8" strokeDasharray="34 116">
            <animate attributeName="stroke-dashoffset" from="150" to="0" dur="1.6s" repeatCount="indefinite" />
          </path>
          {[14, 72, 130].map((x) => (
            <circle key={x} cx={x} cy="14" r="10" fill="var(--paper)" stroke="var(--ink)" strokeWidth="5" />
          ))}
        </svg>
      </div>
      <p className="progress-text">
        {progressText}
        {elapsedSeconds > 0 && (
          <span className="elapsed-time"> ({elapsedSeconds}s)</span>
        )}
      </p>
    </div>
  );
}

