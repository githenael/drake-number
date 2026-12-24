import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import '@testing-library/jest-dom';
import ArtistSelector from './ArtistSelector';

const reply = (status: number, body: unknown) => ({
  ok: status < 400,
  status,
  json: async () => body,
});

describe('ArtistSelector search', () => {
  const realFetch = global.fetch;
  const fetchMock = jest.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    global.fetch = fetchMock as unknown as typeof fetch;
    jest.spyOn(console, 'error').mockImplementation(() => {});
  });

  afterEach(() => {
    global.fetch = realFetch;
    jest.restoreAllMocks();
  });

  const type = (value: string) => {
    fireEvent.change(screen.getByRole('textbox'), { target: { value } });
  };

  test('says so when the API is down', async () => {
    fetchMock.mockResolvedValue(reply(502, {}));
    render(<ArtistSelector id="source" onSelect={() => {}} />);
    type('SZA');
    expect(await screen.findByRole('status')).toHaveTextContent(/isn't working right now/);
  });

  test('says so when nothing matches', async () => {
    fetchMock.mockResolvedValue(reply(200, []));
    render(<ArtistSelector id="source" onSelect={() => {}} />);
    type('zzzz');
    expect(await screen.findByRole('status')).toHaveTextContent('No artists found.');
  });

  test('clears the message and shows results once search works again', async () => {
    fetchMock.mockResolvedValueOnce(reply(502, {}));
    fetchMock.mockResolvedValueOnce(reply(200, [{ id: '1', name: 'SZA', image_url: null }]));
    render(<ArtistSelector id="source" onSelect={() => {}} />);
    type('SZ');
    await screen.findByRole('status');
    type('SZA');
    expect(await screen.findByRole('option')).toHaveTextContent('SZA');
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });
});
