# Manual Testing: Configuration Module

This document describes how to manually test the configuration module and startup validation.

## Test 1: Missing Environment Variables (Should Fail Fast)

Test that the server fails to start with a clear error message when required environment variables are missing.

**Note:** Since `load_dotenv()` automatically loads from `.env` if it exists, you need to temporarily move/rename the `.env` file to test missing credentials.

### Steps:

1. **Temporarily rename the .env file:**
   ```bash
   # Backup your .env file
   mv .env .env.backup
   ```

2. **Unset required environment variables (in case they're set in shell):**
   ```bash
   unset SPOTIFY_CLIENT_ID
   unset SPOTIFY_CLIENT_SECRET
   ```

3. **Try to start the server:**
   ```bash
   drake-number api
   ```

4. **Expected Result:**
   - Server should **NOT** start
   - You should see an error message like:
     ```
     ERROR: Configuration failed: Required environment variable SPOTIFY_CLIENT_ID is not set. Please set SPOTIFY_CLIENT_ID in your environment or .env file.
     ```
   - Exit code should be non-zero (1)

5. **Restore your .env file:**
   ```bash
   mv .env.backup .env
   ```

---

## Test 2: Server Boots with .env.dev and Prints Configuration

Test that the server starts successfully when configuration is provided via `.env.dev` file and logs the effective configuration.

### Steps:

1. **Ensure you have a `.env.dev` file with required variables:**
   ```bash
   # Example .env.dev file contents:
   SPOTIFY_CLIENT_ID=your_client_id_here
   SPOTIFY_CLIENT_SECRET=your_client_secret_here
   ENV=dev
   RATE_LIMIT_PER_MIN=10
   MAX_DEPTH=8
   MAX_NODES=50000
   MAX_TRACKS=400
   ```

2. **Start the server with --env-file flag:**
   ```bash
   drake-number api --env-file .env.dev
   ```

3. **Expected Result:**
   - Server should start successfully
   - You should see configuration logging output like:
     ```
     INFO - ============================================================
     INFO - Drake Number Configuration
     INFO - ============================================================
     INFO - Environment: DEV
     INFO - Spotify Client ID: your_cli... (first 8 chars only)
     INFO - Cache DB Path: drake_cache.sqlite
     INFO - 
     INFO - Rate Limits:
     INFO -   Compute endpoint: 10 requests/minute per IP
     INFO - 
     INFO - Server-Side Caps:
     INFO -   MAX_DEPTH: 8
     INFO -   MAX_NODES: 50000
     INFO -   MAX_TRACKS: 400
     INFO - ============================================================
     ```
   - Server should be listening on `http://127.0.0.1:8000`

4. **Verify server is running:**
   ```bash
   # In another terminal, test the health endpoint
   curl http://localhost:8000/api/health
   # Should return: {"status":"ok"}
   ```

---

## Test 3: Configuration Override via Environment Variables

Test that environment variables override defaults.

### Steps:

1. **Set environment variables with custom values:**
   ```bash
   export SPOTIFY_CLIENT_ID=test_id
   export SPOTIFY_CLIENT_SECRET=test_secret
   export ENV=prod
   export RATE_LIMIT_PER_MIN=20
   export MAX_DEPTH=10
   export MAX_NODES=100000
   export MAX_TRACKS=500
   ```

2. **Start the server:**
   ```bash
   drake-number api
   ```

3. **Expected Result:**
   - Server should start successfully
   - Configuration log should show your custom values:
     ```
     INFO - Environment: PROD
     INFO - Rate Limits:
     INFO -   Compute endpoint: 20 requests/minute per IP
     INFO - Server-Side Caps:
     INFO -   MAX_DEPTH: 10
     INFO -   MAX_NODES: 100000
     INFO -   MAX_TRACKS: 500
     ```

---

## Test 4: Cache DB Path Priority

Test that cache DB path respects priority: `CACHE_DB_URL` > `SQLITE_PATH` > `DRAKE_CACHE_PATH` > default

### Steps:

1. **Test with CACHE_DB_URL:**
   ```bash
   export SPOTIFY_CLIENT_ID=test_id
   export SPOTIFY_CLIENT_SECRET=test_secret
   export CACHE_DB_URL=/tmp/test_cache_url.db
   export SQLITE_PATH=/tmp/test_sqlite.db
   export DRAKE_CACHE_PATH=/tmp/test_drake.db
   
   drake-number api
   ```
   - Expected: Cache DB Path should be `/tmp/test_cache_url.db`

2. **Test with SQLITE_PATH (CACHE_DB_URL unset):**
   ```bash
   unset CACHE_DB_URL
   export SQLITE_PATH=/tmp/test_sqlite.db
   export DRAKE_CACHE_PATH=/tmp/test_drake.db
   
   drake-number api
   ```
   - Expected: Cache DB Path should be `/tmp/test_sqlite.db`

3. **Test with DRAKE_CACHE_PATH (others unset):**
   ```bash
   unset CACHE_DB_URL
   unset SQLITE_PATH
   export DRAKE_CACHE_PATH=/tmp/test_drake.db
   
   drake-number api
   ```
   - Expected: Cache DB Path should be `/tmp/test_drake.db`

4. **Test default (all unset):**
   ```bash
   unset CACHE_DB_URL
   unset SQLITE_PATH
   unset DRAKE_CACHE_PATH
   
   drake-number api
   ```
   - Expected: Cache DB Path should be `drake_cache.sqlite` (default)
   - Should see a warning about using default path

---

## Quick Test Script

You can use this script to quickly test the configuration:

```bash
#!/bin/bash
# Quick config test script

echo "=== Test 1: Missing env vars (should fail) ==="
unset SPOTIFY_CLIENT_ID SPOTIFY_CLIENT_SECRET
drake-number api 2>&1 | head -5

echo ""
echo "=== Test 2: With .env.dev (should succeed) ==="
export SPOTIFY_CLIENT_ID=test_id
export SPOTIFY_CLIENT_SECRET=test_secret
drake-number api --env-file .env.dev 2>&1 | grep -A 20 "Drake Number Configuration"
```

---

## Notes

- The configuration is loaded **before** the server starts, so validation happens immediately
- Error messages are clear and tell you exactly what's missing
- Configuration is logged once at startup, showing all effective values
- The server will **not** start if required configuration is missing (fail-fast behavior)

