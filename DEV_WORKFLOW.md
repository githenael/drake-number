# Development Workflow: When to Restart vs Refresh

## Quick Reference

### 🔄 **Just Refresh Browser** (Cmd+R / Ctrl+R)

**Frontend changes (Next.js auto-reloads these):**
- ✅ React component changes (`.tsx` files)
- ✅ TypeScript changes
- ✅ CSS/styling changes (including `styled-jsx`)
- ✅ Changes to `ArtistSelector.tsx`, `PathResults.tsx`, `page.tsx`, etc.

**Backend changes (IF using `--reload` flag):**
- ✅ Python code changes (`.py` files)
- ✅ API endpoint changes
- ✅ Changes to `api.py`, `cli.py`, `spotify_client.py`, etc.

### 🔄 **Restart Backend Server** (`drake-number api` or `drake-number api --reload`)

- ❌ Changes to environment variables (`.env`, `.env.dev`)
- ❌ Installing new Python packages (`pip install ...`)
- ❌ Changes to `pyproject.toml` dependencies
- ❌ **If NOT using `--reload` flag:** Any Python code changes

### 🔄 **Restart Frontend Server** (`npm run dev`)

- ❌ Installing new npm packages (`npm install ...`)
- ❌ Changes to `package.json`
- ❌ Changes to `next.config.js`
- ❌ Changes to `tsconfig.json`
- ❌ Changes to `.env.local` (environment variables)

## Development Tips

### For Fast Development (Backend Auto-Reload)

Start backend with auto-reload enabled:
```bash
drake-number api --reload
```

This way, you only need to refresh the browser after backend changes!

### Typical Workflow

1. **Starting development:**
   ```bash
   # Terminal 1: Backend (with auto-reload)
   drake-number api --reload
   
   # Terminal 2: Frontend
   cd frontend && npm run dev
   ```

2. **Making frontend changes:**
   - Edit `.tsx` files → Browser auto-refreshes
   - No server restart needed!

3. **Making backend changes:**
   - If using `--reload`: Edit `.py` files → Refresh browser
   - If NOT using `--reload`: Edit `.py` files → Restart backend → Refresh browser

4. **Installing packages:**
   - Python package: `pip install X` → Restart backend
   - npm package: `npm install X` → Restart frontend

## Common Scenarios

| Change | Action |
|--------|--------|
| Edit `ArtistSelector.tsx` | Refresh browser |
| Edit `api.py` | Refresh browser (if `--reload`) OR Restart backend |
| Add CORS middleware | Restart backend |
| Change `.env` file | Restart backend |
| Add new React component | Refresh browser |
| Install new npm package | Restart frontend |
| Install new Python package | Restart backend |
| Change `next.config.js` | Restart frontend |

