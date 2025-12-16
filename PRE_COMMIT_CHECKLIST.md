# Pre-Commit Testing Checklist

## Quick Automated Tests

✅ **Frontend Tests** (Playwright E2E):
```bash
cd frontend && npm test
```
✅ All 7 tests passing

✅ **Backend API Health Check**:
```bash
curl http://localhost:8000/api/health
```
✅ Returns: `{"status":"ok"}`

✅ **Backend API Search**:
```bash
curl 'http://localhost:8000/api/search?q=Drake&limit=3'
```
✅ Returns JSON array with artist results

## Manual Testing (5 minutes)

### 1. Frontend - Search & Select Artists
- [ ] Open http://localhost:3000
- [ ] Type "Drake" in Source field → dropdown appears with results
- [ ] Click on an artist → "Selected: Drake" appears
- [ ] Type "Taylor Swift" in Target field → dropdown appears
- [ ] Click on an artist → "Selected: Taylor Swift" appears
- [ ] Submit button becomes enabled

### 2. Frontend - Compute Path
- [ ] Click "Find Path" button
- [ ] Button shows "⏳ Computing..." 
- [ ] Results appear (or "No path found" if no connection)
- [ ] If results: path steps, stats, and visualization display correctly

### 3. Browser Console Check
- [ ] Open DevTools (F12) → Console tab
- [ ] No red errors
- [ ] Search results log appears: "Search results: [...]"
- [ ] Network tab shows successful API calls (200 status)

### 4. Quick Edge Cases
- [ ] Try submitting without selecting both artists → button should stay disabled
- [ ] Try a second search with different artists → old results replaced
- [ ] Try searching for an artist that doesn't exist → should handle gracefully

## If Everything Above Passes ✅

You're ready to commit! Suggested commit message:
```
feat: Add CORS support for Next.js frontend

- Add CORSMiddleware to FastAPI backend
- Allow requests from localhost:3000
- Fix dropdown visibility issues
- Improve click handlers for artist selection
```

## Before Pushing

1. ✅ All tests passing
2. ✅ Manual testing successful
3. ✅ No console errors
4. ✅ CORS headers working (no CORS errors in console)
5. ✅ Dropdown appears and works correctly

