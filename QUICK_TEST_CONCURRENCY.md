# Quick Test: Compute Concurrency Guard

## Understanding the Difference

- **Rate Limiting**: Limits requests per time period (e.g., 8 requests per minute)
- **Concurrency Limiting**: Limits simultaneous requests (e.g., max 2 at the same time)

Even if you're rate limited, you can still test concurrency by making requests quickly (before the time window resets).

## Option 1: Use the Test Script

1. Make sure your API server is running:
   ```bash
   drake-number api
   ```

2. In another terminal, run the test script:
   ```bash
   python test_concurrency_guard.py
   ```

3. If rate limited, use dev credentials:
   ```bash
   SPOTIFY_CLIENT_ID=<dev_id> SPOTIFY_CLIENT_SECRET=<dev_secret> python test_concurrency_guard.py
   ```

## Option 2: Manual Testing with curl

### Test 1: Multiple concurrent requests

In one terminal, start 4 requests at the same time:

```bash
# Terminal 1-4: Run these simultaneously
curl -X POST http://localhost:8000/api/compute \
  -H "Content-Type: application/json" \
  -d '{"source":{"id":"2YZyLoL8N0Wb9xBt1NhZWg"},"target":{"id":"3TVXtAsR1Inumwj472S9r4"},"mode":"fast"}' &

curl -X POST http://localhost:8000/api/compute \
  -H "Content-Type: application/json" \
  -d '{"source":{"id":"2YZyLoL8N0Wb9xBt1NhZWg"},"target":{"id":"3TVXtAsR1Inumwj472S9r4"},"mode":"fast"}' &

curl -X POST http://localhost:8000/api/compute \
  -H "Content-Type: application/json" \
  -d '{"source":{"id":"2YZyLoL8N0Wb9xBt1NhZWg"},"target":{"id":"3TVXtAsR1Inumwj472S9r4"},"mode":"fast"}' &

curl -X POST http://localhost:8000/api/compute \
  -H "Content-Type: application/json" \
  -d '{"source":{"id":"2YZyLoL8N0Wb9xBt1NhZWg"},"target":{"id":"3TVXtAsR1Inumwj472S9r4"},"mode":"fast"}' &

wait
```

**Expected results:**
- At most 2 should succeed or start processing (global limit of 2)
- At least 2 should return `429` with `{"code": "COMPUTE_BUSY"}`
- The error message should say "Compute in progress—try again soon"

### Test 2: Verify search bypasses guard

While compute requests might be busy, search should still work:

```bash
curl http://localhost:8000/api/search?q=Drake&limit=5
```

This should return `200 OK` with search results, even if compute is at capacity.

## Option 3: Check Server Logs

When the concurrency guard triggers, you should see in the server logs that requests are being processed, and some will return immediately with 429 status.

## Option 4: Use Unit Tests

The concurrency tests in the test suite can verify the logic:

```bash
python -m pytest tests/test_api_concurrency.py -xvs
```

## What to Look For

**Success indicators:**
- ✅ Requests return `429` status with `{"code": "COMPUTE_BUSY"}`
- ✅ Error message says "Compute in progress—try again soon"
- ✅ At most 2 requests proceed simultaneously (global limit)
- ✅ Search endpoints still work (bypass guard)
- ✅ After requests complete, new requests can proceed

**If you see `RATE_LIMITED` instead:**
- That's the rate limiter (8 requests/minute), not the concurrency guard
- Wait a minute or use dev credentials to test concurrency
- The concurrency guard checks happen first, so if you see `COMPUTE_BUSY`, it's working!

## Rate Limited? Here's How to Test Anyway

1. **Use dev credentials**: Switch to your dev Spotify app
2. **Wait for rate limit window**: Wait 60 seconds for the rate limit window to reset
3. **Test quickly**: Make multiple requests within the same second to test concurrency before rate limiting kicks in
4. **Use test suite**: The unit tests mock the API calls, so they work even when rate limited

