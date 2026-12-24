import { render } from '@testing-library/react';
import '@testing-library/jest-dom';
import Coverage, { CoverageInfo } from './Coverage';

const both = (a: object, b: object, checked = false): CoverageInfo => ({
  checked,
  artists: [{ name: 'Jorjiana', ...a }, { name: 'Remi Wolf', ...b }] as CoverageInfo['artists'],
});
const text = (coverage: CoverageInfo, steps: number) => render(<Coverage coverage={coverage} steps={steps} />).container.textContent;

test('a settled answer says what was read', () => {
  expect(text(both({ state: 'read', songs: 1 }, { state: 'read', songs: 1210 }, true), 2)).toBe(
    'Checked. We read every song MusicBrainz lists (1 song for Jorjiana and 1,210 songs for Remi Wolf) and nothing shorter turned up.',
  );
});

test('an unsettled answer says what is missing', () => {
  const line = text(both({ state: 'reading' }, { state: 'not_listed' }), 5);
  expect(line).toMatch(/^Best so far\. We're still reading Jorjiana's songs/);
  expect(line).toContain("couldn't find Remi Wolf on MusicBrainz");
});

test('no route is never presented as final', () => {
  expect(text(both({ state: 'read', songs: 9 }, { state: 'read', songs: 9 }), 0)).toMatch(/^Not settled\./);
});

test('one song needs no explanation', () => {
  expect(text(both({ state: 'failed' }, { state: 'failed' }, true), 1)).toBe('');
});
