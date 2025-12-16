# Manual Testing Guide

## Prerequisites

1. FastAPI backend must be running
2. Node.js and npm/pnpm installed
3. Dependencies installed (`npm install`)

## Quick Start

### Terminal 1: Start Backend
```bash
# From project root
drake-number api
```
✅ You should see: `Starting FastAPI server on http://127.0.0.1:8000`

### Terminal 2: Start Frontend
```bash
# From frontend directory
cd frontend
npm run dev
```
✅ You should see: `Ready in X ms` and `○ Local: http://localhost:3000`

### Open Browser
Navigate to: **http://localhost:3000**

## Test Scenarios

### 1. Page Load
- [ ] Page loads successfully
- [ ] Title "🎵 Drake Number" is visible
- [ ] Form with two input fields is visible
- [ ] Submit button is disabled initially

### 2. Artist Search (Source)
- [ ] Click in "Source Artist" input
- [ ] Type "Drake" (or any artist name)
- [ ] Dropdown appears with artist results (should appear quickly)
- [ ] Results show artist images and names
- [ ] Click on an artist OR press ArrowDown + Enter
- [ ] "Selected: [Artist Name]" appears below input
- [ ] Input field shows the selected artist name

### 3. Artist Search (Target)
- [ ] Click in "Target Artist" input
- [ ] Type "Taylor Swift" (or any artist name)
- [ ] Dropdown appears with results
- [ ] Select an artist
- [ ] "Selected: [Artist Name]" appears
- [ ] Submit button becomes enabled

### 4. Form Submission (Success)
- [ ] Select both Source and Target artists
- [ ] Click "Find Path" button
- [ ] Button shows "⏳ Computing..." while processing
- [ ] Results appear showing:
  - [ ] "Path Found! (X steps)" header
  - [ ] Stats (duration, nodes visited, API calls)
  - [ ] Visual path representation
  - [ ] Full path list with track names
  - [ ] Each step shows: "Artist A → Artist B via 'Track Name'"

### 5. Form Submission (No Path Found)
- [ ] Select two artists that likely have no connection
- [ ] Click "Find Path"
- [ ] Error message appears (or "No path found" message)
- [ ] Form remains usable for another search

### 6. Error Handling
- [ ] Try to submit without selecting artists
  - [ ] Button should be disabled
  - [ ] Can't submit
- [ ] If backend is down, error message should appear
- [ ] Error messages are clear and helpful

### 7. Caching (Performance)
- [ ] Search for "Drake" first time (may take ~500ms)
- [ ] Search for "Drake" again immediately
- [ ] Second search should be instant (< 50ms)
- [ ] Same artist appears in dropdown

### 8. UI/UX
- [ ] Page is responsive (try resizing browser)
- [ ] Loading states are visible
- [ ] Error messages are visible and clear
- [ ] Selected artists are clearly indicated
- [ ] Path visualization is readable
- [ ] Stats are formatted nicely

### 9. Keyboard Navigation
- [ ] Can tab between inputs
- [ ] ArrowDown key navigates dropdown
- [ ] Enter key selects from dropdown
- [ ] Form can be submitted with keyboard

### 10. Multiple Searches
- [ ] Complete a search successfully
- [ ] Change source artist to a different one
- [ ] Submit again
- [ ] New results appear correctly
- [ ] Old results are replaced

## Common Issues & Solutions

### Frontend won't start
- Check if port 3000 is already in use
- Run `npm install` to ensure dependencies are installed
- Check for errors in terminal

### API calls failing
- Verify backend is running on port 8000
- Check browser console (F12) for CORS errors
- Verify `.env.local` has correct `NEXT_PUBLIC_API_URL` if custom

### Dropdown not appearing
- Check browser console for errors
- Verify `/api/search` endpoint is working (test with curl)
- Check network tab to see if requests are being made

### Button stays disabled
- Ensure both artists are selected (check for "Selected:" messages)
- Check browser console for JavaScript errors
- Verify React state is updating correctly

## Browser Console Checks

Open browser DevTools (F12) and check:
- **Console tab**: No red errors
- **Network tab**: API calls to `/api/search` and `/api/compute` are successful
- **Network tab**: Response times (cached searches should be < 50ms)

## Sample Test Cases

### Test Case 1: Known Connection
- Source: "Taylor Swift"
- Target: "Drake"
- Expected: Should find path (likely via Kendrick Lamar or another collaborator)

### Test Case 2: Direct Connection
- Source: "Drake"
- Target: "The Weeknd"
- Expected: Direct connection (1 step) if they've collaborated

### Test Case 3: No Connection
- Source: Very obscure artist
- Target: Another very obscure artist
- Expected: "No path found" or error message

### Test Case 4: Edge Cases
- Very long artist names
- Special characters in names
- Same artist for source and target
- Rapidly changing selections

