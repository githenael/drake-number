#!/bin/bash
# Quick test script for /api/search endpoint

echo "Testing /api/search endpoint..."
echo ""

# Test 1: Basic search
echo "Test 1: Search for 'Drake'"
curl -s "http://localhost:8000/api/search?q=Drake&limit=8" | python3 -m json.tool
echo ""
echo "---"
echo ""

# Test 2: Search with exact match
echo "Test 2: Search for 'Taylor Swift' (should prioritize exact match)"
curl -s "http://localhost:8000/api/search?q=Taylor%20Swift&limit=5" | python3 -m json.tool
echo ""
echo "---"
echo ""

# Test 3: Test cache (second call should be faster)
echo "Test 3: Same search again (should hit cache)"
time curl -s "http://localhost:8000/api/search?q=Drake&limit=8" > /dev/null
echo ""
echo "---"
echo ""

# Test 4: Empty query (should fail)
echo "Test 4: Empty query (should return 400)"
curl -s -w "\nHTTP Status: %{http_code}\n" "http://localhost:8000/api/search?q="
echo ""
echo "---"
echo ""

# Test 5: Custom limit
echo "Test 5: Custom limit of 3"
curl -s "http://localhost:8000/api/search?q=Kendrick&limit=3" | python3 -m json.tool
echo ""

