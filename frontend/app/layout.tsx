import type { Metadata, Viewport } from 'next';
import '@fontsource-variable/overpass';
import './globals.css';
import SiteHeader from '@/components/SiteHeader';

export const metadata: Metadata = {
  title: 'Drake Number: how many songs away is any artist?',
  description: 'Find the shortest chain of shared songs between any two artists, drawn as a transit map.',
};

export const viewport: Viewport = { themeColor: '#1d2f8f' };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <SiteHeader />
        {children}
        <footer className="foot">
          Collaborations come from Spotify searches and <a href="https://musicbrainz.org">MusicBrainz</a>. The game uses MusicBrainz only.
        </footer>
      </body>
    </html>
  );
}
