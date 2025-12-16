import type { Metadata } from 'next';

export const metadata: Metadata = {
  title: 'Drake Number - Find Collaboration Paths',
  description: 'Find the shortest collaboration path between music artists on Spotify',
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}

