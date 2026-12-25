/** How sure an answer is, from the API's `coverage`. */
export interface CoverageInfo {
  checked: boolean;
  state: 'checked' | 'beyond' | 'checking' | 'not_listed' | 'failed';
  missing: string[];
  /** Day the full MusicBrainz copy behind this answer was made. Empty if only parts were read. */
  as_of?: string;
}

function explain({ state, missing }: CoverageInfo) {
  switch (state) {
    case 'beyond': return "MusicBrainz lists no song they made together and nobody who has a song with both, so it's not 1 or 2. A shorter route could still run through artists we haven't read.";
    case 'checking': return "We're still reading MusicBrainz. This updates by itself if something shorter turns up.";
    case 'not_listed': return `We couldn't find ${missing.join(' or ')} on MusicBrainz.`;
    default: return "We couldn't finish checking MusicBrainz this time. Try again in a minute.";
  }
}

const day = (iso: string) =>
  new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-US', { month: 'long', day: 'numeric', year: 'numeric', timeZone: 'UTC' });

export default function Coverage({ coverage, steps }: { coverage: CoverageInfo; steps: number }) {
  if (steps === 1) return null; // the song is the proof
  if (coverage.checked && coverage.as_of) {
    return (
      <p className="coverage">
        <b>Checked.</b> {steps ? 'No shorter route exists' : 'No chain of songs connects these two'} in all of MusicBrainz, as of {day(coverage.as_of)}.
      </p>
    );
  }
  if (coverage.checked) {
    return (
      <p className="coverage">
        <b>Checked.</b> MusicBrainz lists no song they made together{steps === 3 && ', and nobody who has a song with both'}.
      </p>
    );
  }
  return <p className="coverage"><b>{steps ? 'Best so far.' : 'Not settled.'}</b> {explain(coverage)}</p>;
}
