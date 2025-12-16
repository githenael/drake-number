document.addEventListener('DOMContentLoaded', function() {
    const form = document.getElementById('searchForm');
    const submitBtn = document.getElementById('submitBtn');
    const btnText = submitBtn.querySelector('.btn-text');
    const btnSpinner = submitBtn.querySelector('.btn-spinner');
    const errorDiv = document.getElementById('error');
    const resultsDiv = document.getElementById('results');
    const noPathDiv = document.getElementById('noPath');

    form.addEventListener('submit', async function(e) {
        e.preventDefault();
        
        // Hide previous results
        errorDiv.style.display = 'none';
        resultsDiv.style.display = 'none';
        noPathDiv.style.display = 'none';
        
        // Get form data
        const source = document.getElementById('source').value.trim();
        const target = document.getElementById('target').value.trim() || 'Drake';
        const widen = document.getElementById('widen').checked;
        
        if (!source) {
            showError('Please enter a source artist name.');
            return;
        }
        
        // Show loading state
        submitBtn.disabled = true;
        btnText.style.display = 'none';
        btnSpinner.style.display = 'inline';
        
        try {
            const response = await fetch('/api/compute', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({
                    source: source,
                    target: target,
                    widen: widen,
                    max_depth: 6,
                    max_nodes: 20000,
                    market: 'US',
                    refresh_cache: false,
                }),
            });
            
            const data = await response.json();
            
            if (data.error) {
                showError(data.error);
            } else if (data.steps === 0 || !data.path || data.path.length === 0) {
                showNoPath();
            } else {
                showResults(data);
            }
        } catch (error) {
            showError('An error occurred while searching. Please try again.');
            console.error('Error:', error);
        } finally {
            // Reset button state
            submitBtn.disabled = false;
            btnText.style.display = 'inline';
            btnSpinner.style.display = 'none';
        }
    });
    
    function showError(message) {
        errorDiv.textContent = message;
        errorDiv.style.display = 'block';
    }
    
    function showNoPath() {
        noPathDiv.style.display = 'block';
    }
    
    function showResults(data) {
        resultsDiv.style.display = 'block';
        
        // Show stats
        const statsSummary = document.getElementById('statsSummary');
        statsSummary.innerHTML = `
            <div class="stat-item">
                <strong>Steps:</strong> ${data.steps}
            </div>
            <div class="stat-item">
                <strong>Duration:</strong> ${data.stats.duration}s
            </div>
            <div class="stat-item">
                <strong>Nodes Visited:</strong> ${data.stats.nodes_visited.toLocaleString()}
            </div>
            <div class="stat-item">
                <strong>API Calls:</strong> ${data.stats.api_calls}
            </div>
        `;
        
        // Show path visualization
        const pathViz = document.getElementById('pathVisualization');
        pathViz.innerHTML = '';
        
        if (data.path && data.path.length > 0) {
            // Show source artist
            const sourceCard = createArtistCard(data.source.name, true);
            pathViz.appendChild(sourceCard);
            
            // Show path steps
            data.path.forEach((step, index) => {
                // Track info
                const trackDiv = document.createElement('div');
                trackDiv.className = 'path-step';
                trackDiv.innerHTML = `
                    <div class="track-info">
                        <div class="track-name">${escapeHtml(step.track_name)}</div>
                        <div style="font-size: 0.8rem; margin-top: 5px;">Connecting track</div>
                    </div>
                    <div class="arrow">↓</div>
                `;
                pathViz.appendChild(trackDiv);
                
                // Next artist
                const artistCard = createArtistCard(step.to_artist, index === data.path.length - 1);
                pathViz.appendChild(artistCard);
            });
        }
        
        // Show path details
        const pathDetails = document.getElementById('pathDetails');
        pathDetails.innerHTML = '<h3>Path Details</h3><ol>';
        
        if (data.path && data.path.length > 0) {
            data.path.forEach((step, index) => {
                pathDetails.innerHTML += `
                    <li>
                        <strong>${escapeHtml(step.from_artist)}</strong> → 
                        <strong>${escapeHtml(step.to_artist)}</strong> 
                        via "<em>${escapeHtml(step.track_name)}</em>"
                    </li>
                `;
            });
        }
        
        pathDetails.innerHTML += '</ol>';
    }
    
    function createArtistCard(artistName, isTarget = false) {
        const card = document.createElement('div');
        card.className = 'artist-card';
        card.innerHTML = `
            <div class="artist-name">${escapeHtml(artistName)}</div>
            ${isTarget ? '<div style="font-size: 0.8rem; margin-top: 5px; opacity: 0.7;">Target</div>' : ''}
        `;
        return card;
    }
    
    function escapeHtml(text) {
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }
});

