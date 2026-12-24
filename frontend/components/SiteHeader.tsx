import Link from 'next/link';
import NavTabs from './NavTabs';

export default function SiteHeader() {
  return (
    <header className="sign">
      <div className="sign-in">
        <h1 className="brand">
          <span className="bullet" aria-hidden="true">D</span>
          <Link href="/">Drake Number</Link>
        </h1>
        <NavTabs />
      </div>
    </header>
  );
}
