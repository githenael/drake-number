import { notFound } from 'next/navigation';
import Game from './Game';

export default function GamePage() {
  if (process.env.NEXT_PUBLIC_SHOW_GAME !== '1') notFound();
  return <Game />;
}
