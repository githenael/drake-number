import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import Game from './Game';

export const metadata: Metadata = { title: 'The Drake Number game' };

export default function GamePage() {
  if (process.env.NEXT_PUBLIC_SHOW_GAME === '0') notFound();
  return <Game />;
}
