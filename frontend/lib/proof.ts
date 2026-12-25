/** Where anyone can check who is credited on a song, or null for sample data. */
export const creditsUrl = (trackId?: string) =>
  trackId?.startsWith('mb:') ? `https://musicbrainz.org/recording/${trackId.slice(3)}` : null;
