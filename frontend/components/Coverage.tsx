/** How sure an answer is, from the API's `coverage`. */
export interface CoverageInfo {
  checked: boolean;
  artists: {
    name: string;
    state: 'read' | 'partly' | 'reading' | 'not_listed' | 'failed';
    songs?: number;
  }[];
}

const count = (n = 0) => `${n.toLocaleString()} ${n === 1 ? 'song' : 'songs'}`;

function gap({ name, state, songs }: CoverageInfo['artists'][number]) {
  switch (state) {
    case 'reading': return `We're still reading ${name}'s songs, so search again in a minute.`;
    case 'partly': return `We've read ${count(songs)} by ${name}, but not all of them.`;
    case 'not_listed': return `We couldn't find ${name} on MusicBrainz, our second source.`;
    case 'failed': return `We couldn't read ${name}'s songs from MusicBrainz this time.`;
    default: return '';
  }
}

export default function Coverage({ coverage, steps }: { coverage: CoverageInfo; steps: number }) {
  const { checked, artists } = coverage;
  if (steps === 1) return null; // the song is the proof
  const read = artists.filter((a) => a.state === 'read');
  const songs = read.map((a) => `${count(a.songs)} for ${a.name}`).join(' and ');
  if (checked) {
    return <p className="coverage"><b>Checked.</b> We read every song MusicBrainz lists ({songs}) and nothing shorter turned up.</p>;
  }
  const gaps = artists.map(gap).filter(Boolean);
  const why = gaps.length
    ? gaps.join(' ')
    : `We read every song MusicBrainz lists (${songs}), so it's not 1 or 2 songs there. A shorter route could still run through artists we haven't read.`;
  return <p className="coverage"><b>{steps ? 'Best so far.' : 'Not settled.'}</b> {why}</p>;
}
