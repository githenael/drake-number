'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';

// The game uses only MusicBrainz data. Build with NEXT_PUBLIC_SHOW_GAME=0 to take it off the site.
const SHOW_GAME = process.env.NEXT_PUBLIC_SHOW_GAME !== '0';

const TABS = [
  { href: '/', label: 'Path finder' },
  ...(SHOW_GAME ? [{ href: '/game', label: 'Game' }] : []),
];

export default function NavTabs() {
  const pathname = usePathname();
  if (TABS.length < 2) return null;
  return (
    <nav className="tabs" aria-label="Sections">
      {TABS.map((t) => {
        const active = t.href === '/' ? pathname === '/' : pathname?.startsWith(t.href);
        return (
          <Link key={t.href} href={t.href} className={active ? 'tab active' : 'tab'} aria-current={active ? 'page' : undefined}>
            {t.label}
          </Link>
        );
      })}
    </nav>
  );
}
