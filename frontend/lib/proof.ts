/** Where anyone can check who is credited on a song, or null for sample data. */
export const creditsUrl = (trackId?: string) =>
  trackId?.startsWith('mb:') ? `https://musicbrainz.org/recording/${trackId.slice(3)}` : null;

/** A GitHub issue with the details filled in, for a credit that isn't a real collaboration. */
export const reportUrl = (song: string, artists: string[]) =>
  `https://github.com/githenael/drake-number/issues/new?${new URLSearchParams({
    title: `Not a real collaboration: ${artists.join(' and ')}`,
    body: `Song: ${song}\nArtists: ${artists.join(', ')}\n\nWhy it doesn't count (a mashup, a sample, someone who isn't on it):\n`,
  })}`;
