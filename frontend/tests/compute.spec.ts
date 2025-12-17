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
});

