# Frontend

Next.js frontend for Drake Number.

## Setup

```bash
npm install
npx playwright install  # First time only
```

Set `NEXT_PUBLIC_API_URL` env var if backend is not on `localhost:8000`.

## Development

```bash
npm run dev
```

Open [http://localhost:3000](http://localhost:3000).

## Testing

```bash
npm run test:component   # components (Jest)
npm test                 # the site and the game in a real browser (Playwright). Starts the API on sample data.
```
