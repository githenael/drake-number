'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';

// Off unless switched on, because Spotify's developer policy doesn't allow games.
export const SHOW_GAME = process.env.NEXT_PUBLIC_SHOW_GAME === '1';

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
      <style jsx>{`
        .tabs {
          display: flex;
          justify-content: center;
          gap: 0.5rem;
          margin-top: 1rem;
        }
        .tabs :global(.tab) {
          padding: 0.45rem 1rem;
          border-radius: 999px;
          color: #444;
          text-decoration: none;
          font-weight: 600;
          border: 1px solid #ddd;
        }
        .tabs :global(.tab.active) {
          background: #1db954;
          border-color: #1db954;
          color: white;
        }
      `}</style>
    </nav>
  );
}
