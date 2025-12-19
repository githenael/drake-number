import { test, expect } from '@playwright/test';

test.describe('Drake Number Compute Page', () => {
  test.beforeEach(async ({ page }) => {
    // Mock API responses
    await page.route('**/api/search*', async (route) => {
      const url = new URL(route.request().url());
      const query = url.searchParams.get('q');

      let mockArtists: Array<{ id: string; name: string; image_url: string; popularity: number }> = [];
      if (query?.toLowerCase().includes('taylor')) {
        mockArtists = [
          {
            id: 'taylor-id',
            name: 'Taylor Swift',
            image_url: 'https://example.com/taylor.jpg',
            popularity: 95,
          },
        ];
      } else if (query?.toLowerCase().includes('drake')) {
        mockArtists = [
          {
            id: 'drake-id',
            name: 'Drake',
            image_url: 'https://example.com/drake.jpg',
            popularity: 98,
          },
        ];
      }

      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(mockArtists),
      });
    });

    await page.route('**/api/compute', async (route) => {
      const request = route.request();
      const postData = request.postDataJSON();

      // Only mock successful response if both artists are selected
      if (postData?.source?.id && postData?.target?.id) {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            source: { id: postData.source.id, name: postData.source.name },
            target: { id: postData.target.id, name: postData.target.name },
            steps: 2,
            path: [
              {
                from_artist: postData.source.name,
                to_artist: 'Kendrick Lamar',
                track_id: 'track1',
                track_name: 'Bad Blood (Remix)',
              },
              {
                from_artist: 'Kendrick Lamar',
                to_artist: postData.target.name,
                track_id: 'track2',
                track_name: 'Poetic Justice',
              },
            ],
            stats: {
              nodes_visited: 150,
              api_calls: 25,
              cache_hits: 0,
              duration: 3.45,
              phases: [
                {
                  name: 'Phase 1',
                  include_groups: 'album,single',
                  max_tracks: 50,
                  duration: 1.5,
                  nodes_visited: 50,
                  api_calls: 10,
                  rate_limits: 0,
                  path_found: true,
                  path_length: 2,
                },
              ],
            },
          }),
        });
      } else {
        await route.fulfill({
          status: 400,
          contentType: 'application/json',
          body: JSON.stringify({ error: 'Missing source or target' }),
        });
      }
    });

    // Mock artist by ID endpoint
    await page.route('**/api/artist/*', async (route) => {
      const url = route.request().url();
      const artistId = url.split('/').pop();
      
      const mockArtists: Record<string, any> = {
        'taylor-id': {
          id: 'taylor-id',
          name: 'Taylor Swift',
          image_url: 'https://example.com/taylor.jpg',
        },
        'drake-id': {
          id: 'drake-id',
          name: 'Drake',
          image_url: 'https://example.com/drake.jpg',
        },
      };
      
      const artist = mockArtists[artistId || ''];
      if (artist) {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify(artist),
        });
      } else {
        await route.fulfill({
          status: 404,
          contentType: 'application/json',
          body: JSON.stringify({ error: 'Artist not found' }),
        });
      }
    });

    await page.goto('/');
  });

  test('loads the page successfully', async ({ page }) => {
    await expect(page.locator('h1')).toContainText('Drake Number');
    await expect(page.locator('form')).toBeVisible();
  });

  test('searches and selects source artist', async ({ page }) => {
    const sourceInput = page.locator('#source');
    await sourceInput.fill('Taylor');
    
    // Wait for dropdown to appear
    await page.waitForSelector('.dropdown', { timeout: 2000 });
    
    // Click on the first result
    await page.locator('.dropdown-item').first().click();
    
    // Verify artist is selected
    await expect(page.locator('.selected-artist')).toContainText('Taylor Swift');
  });

  test('searches and selects target artist', async ({ page }) => {
    const targetInput = page.locator('#target');
    
    // Clear default value if any
    await targetInput.clear();
    await targetInput.fill('Drake');
    
    // Wait for dropdown
    await page.waitForSelector('.dropdown', { timeout: 2000 });
    
    // Click on the first result
    await page.locator('.dropdown-item').first().click();
    
    // Verify artist is selected
    await expect(page.locator('.selected-artist')).toContainText('Drake');
  });

  test('submits form and displays results', async ({ page }) => {
    // Select source artist
    const sourceInput = page.locator('#source');
    await sourceInput.fill('Taylor');
    await page.waitForSelector('.dropdown', { timeout: 2000 });
    await page.locator('.dropdown-item').first().click();
    
    // Wait for source to be selected - need to wait a bit for the dropdown to close
    await page.waitForTimeout(200);
    await expect(page.locator('.selected-artist').first()).toContainText('Taylor Swift');

    // Select target artist - use keyboard navigation for more reliability
    const targetInput = page.locator('#target');
    await targetInput.click();
    await targetInput.clear();
    await targetInput.fill('Drake');
    await page.waitForSelector('.dropdown', { timeout: 2000 });
    
    // Use keyboard to select first item
    await page.waitForTimeout(300);
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('Enter');
    
    // Wait for button to be enabled (indicates both artists are selected)
    const submitButton = page.locator('button[type="submit"]');
    await expect(submitButton).toBeEnabled({ timeout: 5000 });

    // Submit form
    await submitButton.click();

    // Progress spinner should appear first
    await expect(page.locator('.compute-progress')).toBeVisible({ timeout: 1000 });

    // Wait for results (spinner should disappear)
    await expect(page.locator('.path-viewer')).toBeVisible({ timeout: 5000 });
    await expect(page.locator('.compute-progress')).not.toBeVisible();
    
    // Verify results content
    await expect(page.locator('.path-title')).toContainText('Path Found');
    await expect(page.locator('.path-title')).toContainText('2 steps');
  });

  test('displays loading state during submission', async ({ page }) => {
    // Select both artists
    const sourceInput = page.locator('#source');
    await sourceInput.fill('Taylor');
    await page.waitForSelector('.dropdown', { timeout: 2000 });
    await page.locator('.dropdown-item').first().click();
    
    // Wait for source selection to complete
    await page.waitForTimeout(200);
    await expect(page.locator('.selected-artist').first()).toContainText('Taylor Swift');

    const targetInput = page.locator('#target');
    await targetInput.click();
    await targetInput.clear();
    await targetInput.fill('Drake');
    await page.waitForSelector('.dropdown', { timeout: 2000 });
    await page.waitForTimeout(300);
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('Enter');
    
    // Wait for button to be enabled
    const submitButton = page.locator('button[type="submit"]');
    await expect(submitButton).toBeEnabled({ timeout: 5000 });

    // Submit and check for loading state
    await submitButton.click();
    
    // Progress spinner should appear immediately
    await expect(page.locator('.compute-progress')).toBeVisible({ timeout: 1000 });
    await expect(page.locator('.compute-progress .progress-text')).toContainText('Finding best path...');
    
    // Button should show loading text
    await expect(submitButton).toContainText(/Computing|Find Path/);
  });

  test('displays error when API fails', async ({ page }) => {
    // Mock API error
    await page.route('**/api/compute', async (route) => {
      await route.fulfill({
        status: 500,
        contentType: 'application/json',
        body: JSON.stringify({
          code: 'SERVER_ERROR',
          message: 'Internal server error',
          error: 'Internal server error',
        }),
      });
    });

    // Select both artists
    const sourceInput = page.locator('#source');
    await sourceInput.fill('Taylor');
    await page.waitForSelector('.dropdown', { timeout: 2000 });
    await page.locator('.dropdown-item').first().click();
    
    // Wait for source selection
    await page.waitForTimeout(200);
    await expect(page.locator('.selected-artist').first()).toContainText('Taylor Swift');

    const targetInput = page.locator('#target');
    await targetInput.click();
    await targetInput.clear();
    await targetInput.fill('Drake');
    await page.waitForSelector('.dropdown', { timeout: 2000 });
    await page.waitForTimeout(300);
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('Enter');
    
    // Wait for button to be enabled
    const submitButton = page.locator('button[type="submit"]');
    await expect(submitButton).toBeEnabled({ timeout: 5000 });

    // Submit
    await submitButton.click();

    // Progress spinner should appear first
    await expect(page.locator('.compute-progress')).toBeVisible({ timeout: 1000 });

    // Check for error message (spinner should disappear)
    await expect(page.locator('.error-message')).toBeVisible({ timeout: 5000 });
    await expect(page.locator('.error-message')).toContainText('Error');
    await expect(page.locator('.compute-progress')).not.toBeVisible();
  });

  test('submit button is disabled when artists not selected', async ({ page }) => {
    const submitButton = page.locator('button[type="submit"]');
    await expect(submitButton).toBeDisabled();
  });

  test('loads shareable link with query params and auto-runs compute', async ({ page }) => {
    // Navigate to page with query params
    await page.goto('/?src=taylor-id&tgt=drake-id&mode=widen');

    // Wait for compute to auto-trigger
    await page.waitForSelector('[data-testid="compute-progress"], .path-viewer, .error-message', {
      timeout: 5000,
    }).catch(() => {
      // If none of these are found, that's okay - just verify URL params are present
    });

    // Verify URL still has params
    const url = page.url();
    expect(url).toContain('src=taylor-id');
    expect(url).toContain('tgt=drake-id');
    expect(url).toContain('mode=widen');

    // Verify compute was triggered (either results or error or loading)
    const hasResults = await page.locator('.path-viewer').isVisible().catch(() => false);
    const hasError = await page.locator('.error-message').isVisible().catch(() => false);
    const hasLoading = await page.locator('.compute-progress').isVisible().catch(() => false);
    
    expect(hasResults || hasError || hasLoading).toBe(true);
  });

  test('updates URL params when compute completes', async ({ page }) => {
    // Search and select source artist
    const sourceInput = page.locator('#source').getByPlaceholder(/search/i);
    await sourceInput.fill('Taylor');
    await page.waitForTimeout(300); // Wait for debounce
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('Enter');
    await page.waitForTimeout(200);

    // Search and select target artist
    const targetInput = page.locator('#target').getByPlaceholder(/search/i);
    await targetInput.fill('Drake');
    await page.waitForTimeout(300); // Wait for debounce
    await targetInput.press('ArrowDown');
    await targetInput.press('Enter');
    await page.waitForTimeout(200);

    // Submit form
    await page.locator('button[type="submit"]').click();

    // Wait for compute to complete
    await page.waitForSelector('.path-viewer, .error-message', { timeout: 10000 });

    // Verify URL was updated with params
    const url = page.url();
    expect(url).toContain('src=taylor-id');
    expect(url).toContain('tgt=drake-id');
    expect(url).toContain('mode=widen');
  });

  test('displays COMPUTE_BUSY message and preserves input', async ({ page }) => {
    // Mock COMPUTE_BUSY response
    await page.route('**/api/compute', async (route) => {
      await route.fulfill({
        status: 429,
        contentType: 'application/json',
        body: JSON.stringify({
          code: 'COMPUTE_BUSY',
          message: 'Compute in progress—try again soon',
          request_id: 'test-request-id',
        }),
      });
    });

    // Select both artists
    const sourceInput = page.locator('#source');
    await sourceInput.fill('Taylor');
    await page.waitForSelector('.dropdown', { timeout: 2000 });
    await page.locator('.dropdown-item').first().click();
    await page.waitForTimeout(200);
    await expect(page.locator('.selected-artist').first()).toContainText('Taylor Swift');

    const targetInput = page.locator('#target');
    await targetInput.click();
    await targetInput.clear();
    await targetInput.fill('Drake');
    await page.waitForSelector('.dropdown', { timeout: 2000 });
    await page.waitForTimeout(300);
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('Enter');

    // Wait for button to be enabled
    const submitButton = page.locator('button[type="submit"]');
    await expect(submitButton).toBeEnabled({ timeout: 5000 });

    // Submit form
    await submitButton.click();

    // Wait for error message
    await expect(page.locator('.error-message')).toBeVisible({ timeout: 5000 });

    // Verify COMPUTE_BUSY message
    await expect(page.locator('.error-message')).toContainText('Compute Busy');
    await expect(page.locator('.error-message')).toContainText('A compute is already running. Wait or cancel the other tab.');

    // Verify input is preserved (artists should still be selected)
    await expect(page.locator('.selected-artist').first()).toContainText('Taylor Swift');
    await expect(page.locator('.selected-artist').last()).toContainText('Drake');
  });

  test('shows cancel button and cancels compute request', async ({ page }) => {
    // Mock a slow compute request
    let resolveCompute: () => void;
    const computePromise = new Promise<void>((resolve) => {
      resolveCompute = resolve;
    });

    await page.route('**/api/compute', async (route) => {
      // Wait for cancellation
      await computePromise;
      
      const request = route.request();
      const postData = request.postDataJSON();

      if (postData?.source?.id && postData?.target?.id) {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            source: { id: postData.source.id, name: postData.source.name },
            target: { id: postData.target.id, name: postData.target.name },
            steps: 2,
            path: [],
            stats: {
              nodes_visited: 150,
              api_calls: 25,
              cache_hits: 0,
              duration: 3.45,
              phases: [],
            },
          }),
        });
      }
    });

    // Select both artists
    const sourceInput = page.locator('#source');
    await sourceInput.fill('Taylor');
    await page.waitForSelector('.dropdown', { timeout: 2000 });
    await page.locator('.dropdown-item').first().click();
    await page.waitForTimeout(200);
    await expect(page.locator('.selected-artist').first()).toContainText('Taylor Swift');

    const targetInput = page.locator('#target');
    await targetInput.click();
    await targetInput.clear();
    await targetInput.fill('Drake');
    await page.waitForSelector('.dropdown', { timeout: 2000 });
    await page.waitForTimeout(300);
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('Enter');

    // Wait for button to be enabled
    const submitButton = page.locator('button[type="submit"]');
    await expect(submitButton).toBeEnabled({ timeout: 5000 });

    // Submit form
    await submitButton.click();

    // Cancel button should appear
    const cancelButton = page.locator('.cancel-btn');
    await expect(cancelButton).toBeVisible({ timeout: 1000 });
    await expect(cancelButton).toContainText('Cancel');

    // Click cancel
    await cancelButton.click();

    // Loading should stop
    await expect(page.locator('.compute-progress')).not.toBeVisible({ timeout: 2000 });
    await expect(cancelButton).not.toBeVisible();

    // Resolve the compute promise to avoid hanging
    resolveCompute!();
  });
});

