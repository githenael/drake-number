# Deploying Spotify Profile Feature to Railway + Vercel

## After Pushing Code

The code changes are ready. Here's what to do:

## Step 1: Update Railway Environment Variables

1. Go to **Railway Dashboard** → Your service → **Settings** → **Variables**

2. **For Primary Profile (Default):**
   - Option A: Use new `_PRIMARY` variables:
     - `SPOTIFY_CLIENT_ID_PRIMARY` = your primary Spotify app client ID
     - `SPOTIFY_CLIENT_SECRET_PRIMARY` = your primary Spotify app client secret
   
   - Option B: Keep using legacy variables (backward compatible):
     - `SPOTIFY_CLIENT_ID` = your primary Spotify app client ID
     - `SPOTIFY_CLIENT_SECRET` = your primary Spotify app client secret
   
   - Set `SPOTIFY_PROFILE=primary` (or leave unset, primary is default)

3. **For Secondary Profile (Optional):**
   - Add secondary credentials:
     - `SPOTIFY_CLIENT_ID_SECONDARY` = your secondary Spotify app client ID
     - `SPOTIFY_CLIENT_SECRET_SECONDARY` = your secondary Spotify app client secret
   
   - Set `SPOTIFY_PROFILE=secondary` to use secondary profile

4. **Keep existing variables:**
   - `APP_ENV=prod` (or leave unset for dev)
   - `RATE_LIMIT_PER_MIN=10` (or leave as default)
   - `MAX_DEPTH=8`, `MAX_NODES=50000`, `MAX_TRACKS=400` (or leave as defaults)

5. Railway will **auto-redeploy** when you push code, OR you can manually restart:
   - Click "..." menu → "Restart"

## Step 2: Verify Deployment

1. **Check Railway logs** for startup messages:
   ```
   Spotify Profile: PRIMARY (or SECONDARY)
   Spotify Client ID: xxxxxxxx...
   Configuration initialized successfully
   ```

2. **Test health endpoint:**
   ```bash
   curl https://drake-number-production.up.railway.app/api/health
   ```
   Should return: `{"status": "ok", "request_id": "..."}`

3. **Test search endpoint:**
   ```bash
   curl "https://drake-number-production.up.railway.app/api/search?q=Drake"
   ```
   Should return JSON with artist results

## Step 3: Vercel (No Changes Needed)

The frontend doesn't need any changes - it just needs:
- `NEXT_PUBLIC_API_URL` = `https://drake-number-production.up.railway.app`
- (Already set, should work as-is)

## Step 4: Testing Full Flow

1. Visit your Vercel frontend URL
2. Search for an artist
3. Compute a path between two artists
4. Verify everything works end-to-end

## Migration Path

**If you currently use legacy variables (`SPOTIFY_CLIENT_ID`):**
- ✅ They still work! No changes needed.
- ✅ Primary profile will automatically use them (backward compatible)
- ⚠️ Optional: Migrate to `_PRIMARY` variables for clarity

**To add secondary profile:**
- Add `SPOTIFY_CLIENT_ID_SECONDARY` and `SPOTIFY_CLIENT_SECRET_SECONDARY`
- Set `SPOTIFY_PROFILE=secondary` to switch to it

## Troubleshooting

**Profile not showing in logs:**
- Check Railway logs after deployment
- Verify `SPOTIFY_PROFILE` is set correctly (primary/secondary)

**Missing credentials error:**
- Verify the correct env vars are set for your selected profile
- Primary needs: `_PRIMARY` vars OR legacy `SPOTIFY_CLIENT_ID/SECRET`
- Secondary needs: `_SECONDARY` vars (required)

**Backend not starting:**
- Check Railway logs for ConfigError messages
- Verify all required credentials are set
