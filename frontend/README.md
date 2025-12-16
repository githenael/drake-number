# Drake Number Frontend

Next.js frontend for the Drake Number tool.

## Setup

1. Install dependencies:
```bash
npm install
# or
pnpm install
```

2. Set up environment variables (optional):
```bash
cp .env.local.example .env.local
# Edit .env.local to set NEXT_PUBLIC_API_URL if your backend is not on localhost:8000
```

3. Make sure the FastAPI backend is running:
```bash
# In the project root
drake-number api
```

## Development

Run the development server:
```bash
npm run dev
# or
pnpm dev
```

Open [http://localhost:3000](http://localhost:3000) in your browser.

## Testing

**First-time setup:** Install Playwright browsers:
```bash
npx playwright install
```

Then run Playwright tests:
```bash
npm test
# or
pnpm test
```

Run tests with UI mode:
```bash
npm run test:ui
# or
pnpm test:ui
```

## Build

Build for production:
```bash
npm run build
npm start
```

