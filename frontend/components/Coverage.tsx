/** How sure an answer is, from the API's `coverage`. */
export interface CoverageInfo {
  checked: boolean;
  state: 'checked' | 'beyond' | 'checking' | 'not_listed' | 'by_name' | 'failed';
  missing: string[];
}

function explain({ state, missing }: CoverageInfo) {
  switch (state) {
    case 'beyond': return "MusicBrainz lists no song they made together and nobody who has a song with both, so it's not 1 or 2. A shorter route could still run through artists we haven't read.";
    case 'checking': return "We're still checking MusicBrainz, so search again in a minute.";
    case 'not_listed': return `We couldn't find ${missing.join(' or ')} on MusicBrainz, our second source.`;
    case 'by_name': return `We could only match ${missing.join(' and ')} to MusicBrainz by name, so it may be someone else with that name.`;
    default: return "We couldn't finish checking MusicBrainz, our second source, this time.";
  }
}

export default function Coverage({ coverage, steps }: { coverage: CoverageInfo; steps: number }) {
  if (steps === 1) return null; // the song is the proof
  if (coverage.checked) {
    return (
      <p className="coverage">
        <b>Checked.</b> MusicBrainz lists no song they made together{steps === 3 && ', and nobody who has a song with both'}.
      </p>
    );
  }
  return <p className="coverage"><b>{steps ? 'Best so far.' : 'Not settled.'}</b> {explain(coverage)}</p>;
}
