# Next.js Frontend Setup

This guide explains how to set up and run the Next.js frontend for Drake Number.

## Prerequisites

- Node.js 18+ installed
- FastAPI backend running on `http://localhost:8000` (run `drake-number api`)

## Setup Steps

1. **Navigate to frontend directory:**
```bash
cd frontend
```

2. **Install dependencies:**
```bash
npm install
# or
pnpm install
```

3. **Optional: Configure API URL**
If your backend is running on a different URL, create `.env.local`:
```bash
cp .env.local.example .env.local
# Edit .env.local to set NEXT_PUBLIC_API_URL
```

4. **Start the development server:**
```bash
npm run dev
# or
pnpm dev
```

5. **Open your browser:**
Navigate to `http://localhost:3000`

## Running Tests

**First-time setup:** Install Playwright browsers:
```bash
npx playwright install
```

Then run Playwright tests:
```bash
# Run Playwright tests
npm test
# or
pnpm test

# Run tests with UI mode (interactive)
npm run test:ui
# or
pnpm test:ui
```

## Features

- **Artist Selectors**: Search and select artists using the `/api/search` endpoint
- **Compute Path**: Submit source and target artists to `/api/compute` 
- **Results Display**: Shows path steps, stats, and visualization
- **Loading States**: Visual feedback during API calls
- **Error Handling**: Displays errors clearly

## Project Structure

```
frontend/
├── app/
│   ├── page.tsx          # Main page component
│   └── layout.tsx        # Root layout
├── components/
│   ├── ArtistSelector.tsx # Artist search and selection component
│   └── PathResults.tsx   # Results display component
├── tests/
│   └── compute.spec.ts   # Playwright E2E tests
├── package.json
├── tsconfig.json
└── playwright.config.ts
```

## Notes

- The frontend uses client-side components (`'use client'`) for interactivity
- API calls are made directly to the FastAPI backend
- Tests mock the API responses for reliable, fast testing
- The app is fully typed with TypeScript

