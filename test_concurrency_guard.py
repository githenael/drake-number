#!/usr/bin/env python3
"""Test script to verify compute concurrency guard is working.

This script makes concurrent compute requests to test:
1. Per-IP limit (max 1 concurrent compute per IP)
2. Global limit (default max 2 concurrent compute total)
3. That search endpoints bypass the guard

Usage:
    python test_concurrency_guard.py

Note: You may need to use dev credentials if rate limited:
    SPOTIFY_CLIENT_ID=<dev_id> SPOTIFY_CLIENT_SECRET=<dev_secret> python test_concurrency_guard.py
"""
import asyncio
import aiohttp
import json
from typing import List, Dict


async def make_compute_request(session: aiohttp.ClientSession, source_id: str, request_num: int) -> Dict:
    """Make a single compute request."""
    url = "http://localhost:8000/api/compute"
    payload = {
        "source": {"id": source_id},
        "target": {"id": "3TVXtAsR1Inumwj472S9r4"},  # Drake's ID
        "mode": "fast",
        "max_depth": 3,
        "max_nodes": 1000,
    }
    
    try:
        async with session.post(url, json=payload) as response:
            status = response.status
            data = await response.json()
            return {
                "request_num": request_num,
                "status": status,
                "code": data.get("code"),
                "message": data.get("message"),
            }
    except Exception as e:
        return {
            "request_num": request_num,
            "status": "ERROR",
            "error": str(e),
        }


async def make_search_request(session: aiohttp.ClientSession, query: str) -> Dict:
    """Make a search request (should bypass concurrency guard)."""
    url = f"http://localhost:8000/api/search?q={query}&limit=5"
    
    try:
        async with session.get(url) as response:
            status = response.status
            data = await response.json()
            return {
                "status": status,
                "code": data.get("code") if isinstance(data, dict) else None,
                "results_count": len(data) if isinstance(data, list) else 0,
            }
    except Exception as e:
        return {
            "status": "ERROR",
            "error": str(e),
        }


async def test_concurrency_guard():
    """Test the concurrency guard with multiple concurrent requests."""
    print("=" * 60)
    print("Testing Compute Concurrency Guard")
    print("=" * 60)
    print("\nThis test makes 4 concurrent compute requests.")
    print("Expected behavior:")
    print("  - At most 2 should proceed (global limit)")
    print("  - At most 1 per IP should proceed (per-IP limit)")
    print("  - Others should return COMPUTE_BUSY (429)")
    print()
    
    async with aiohttp.ClientSession() as session:
        # Use a real artist ID for testing (Kendrick Lamar)
        source_id = "2YZyLoL8N0Wb9xBt1NhZWg"
        
        # Make 4 concurrent compute requests
        print("Making 4 concurrent compute requests...")
        tasks = [
            make_compute_request(session, source_id, i + 1)
            for i in range(4)
        ]
        results = await asyncio.gather(*tasks)
        
        print("\nResults:")
        print("-" * 60)
        busy_count = 0
        success_count = 0
        rate_limited_count = 0
        
        for result in results:
            req_num = result["request_num"]
            status = result["status"]
            code = result.get("code")
            message = result.get("message", "")
            
            print(f"Request {req_num}: Status {status}", end="")
            if code == "COMPUTE_BUSY":
                print(f" - COMPUTE_BUSY ✓ (concurrency guard working)")
                busy_count += 1
            elif code == "RATE_LIMITED":
                print(f" - RATE_LIMITED (rate limit, not concurrency)")
                rate_limited_count += 1
            elif status == 200 or status == 404:
                print(f" - Success/No Path")
                success_count += 1
            else:
                print(f" - Code: {code}, Message: {message}")
        
        print("-" * 60)
        print(f"\nSummary:")
        print(f"  Success/Processing: {success_count}")
        print(f"  COMPUTE_BUSY (concurrency guard): {busy_count}")
        print(f"  RATE_LIMITED: {rate_limited_count}")
        
        if busy_count > 0:
            print(f"\n✓ Concurrency guard is working! ({busy_count} requests were blocked)")
        else:
            print(f"\n⚠ No COMPUTE_BUSY responses. This could mean:")
            print(f"  - Requests completed too quickly (no actual concurrency)")
            print(f"  - Rate limiting is blocking before concurrency check")
            print(f"  - Server configuration needs verification")
        
        # Test that search bypasses concurrency guard
        print("\n" + "=" * 60)
        print("Testing that search bypasses concurrency guard...")
        print("=" * 60)
        
        # Make search requests even while compute might be busy
        search_results = []
        for query in ["Drake", "Kendrick", "Taylor"]:
            result = await make_search_request(session, query)
            search_results.append(result)
        
        print("\nSearch results:")
        all_search_success = True
        for i, result in enumerate(search_results, 1):
            status = result["status"]
            if status == 200:
                print(f"  Search {i}: Success (status {status})")
            else:
                print(f"  Search {i}: Failed (status {status}, code: {result.get('code')})")
                all_search_success = False
        
        if all_search_success:
            print("\n✓ Search endpoints correctly bypass concurrency guard")
        else:
            print("\n⚠ Some search requests failed (may be rate limited)")


if __name__ == "__main__":
    print("Note: Make sure the API server is running on http://localhost:8000")
    print("Press Ctrl+C to cancel, or wait 3 seconds to start...")
    try:
        import time
        time.sleep(3)
    except KeyboardInterrupt:
        print("\nCancelled")
        exit(0)
    
    try:
        asyncio.run(test_concurrency_guard())
    except KeyboardInterrupt:
        print("\n\nTest interrupted")
    except Exception as e:
        print(f"\n\nError: {e}")
        import traceback
        traceback.print_exc()


