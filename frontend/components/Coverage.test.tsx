import { render } from '@testing-library/react';
import '@testing-library/jest-dom';
import Coverage, { CoverageInfo } from './Coverage';

const text = (state: CoverageInfo['state'], steps: number, missing: string[] = []) =>
  render(<Coverage coverage={{ checked: state === 'checked', state, missing }} steps={steps} />).container.textContent;

test('a settled answer says what was ruled out', () => {
  expect(text('checked', 2)).toBe('Checked. MusicBrainz lists no song they made together.');
  expect(text('checked', 3)).toBe('Checked. MusicBrainz lists no song they made together, and nobody who has a song with both.');
});

test('an unsettled answer says why', () => {
  expect(text('checking', 5)).toMatch(/^Best so far\. We're still checking/);
  expect(text('not_listed', 5, ['Remi Wolf'])).toContain("couldn't find Remi Wolf on MusicBrainz");
  expect(text('by_name', 3, ['Dave'])).toContain('could only match Dave');
  expect(text('beyond', 5)).toContain("it's not 1 or 2");
});

test('no route is never presented as final', () => {
  expect(text('beyond', 0)).toMatch(/^Not settled\./);
});

test('one song needs no explanation', () => {
  expect(text('checked', 1)).toBe('');
});
