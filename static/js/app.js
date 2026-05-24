document.addEventListener('DOMContentLoaded', () => {
    // Elements
    const urlInput = document.getElementById('target-url');
    const startBrowserBtn = document.getElementById('start-browser-btn');
    const extractPageBtn = document.getElementById('extract-page-btn');
    const autoExtractBtn = document.getElementById('auto-extract-btn');
    const interactiveControls = document.getElementById('interactive-controls');
    const bulkDeleteBtn = document.getElementById('bulk-delete-btn');
    const selectedCountSpan = document.getElementById('selected-count');
    
    const loadingIndicator = document.getElementById('loading-indicator');
    const loadingText = document.getElementById('loading-text');
    const statusMessage = document.getElementById('status-message');
    const productsGrid = document.getElementById('products-grid');
    const searchInput = document.getElementById('search-input');
    const sortSelect = document.getElementById('sort-select');
    const exportBtn = document.getElementById('export-btn');
    const toastContainer = document.getElementById('toast-container');
    
    // Stats elements
    const totalProducts = document.getElementById('total-products');
    const totalSources = document.getElementById('total-sources');
    const totalSessions = document.getElementById('total-sessions');

    // Selection state
    let selectedIds = new Set();

    // Polling variables
    let activeTaskId = null;
    let pollingInterval = null;
    let browserPollingInterval = null;

    // Initial load
    loadProducts();
    loadStats();
    
    // تشغيل الـ Ping التلقائي
    startPingInterval();

    // Event Listeners
    startBrowserBtn.addEventListener('click', handleStartBrowser);
    extractPageBtn.addEventListener('click', handleExtractPage);
    autoExtractBtn.addEventListener('click', handleAutoExtract);
    const autoScrollBtn = document.getElementById('auto-scroll-btn');
    if(autoScrollBtn) autoScrollBtn.addEventListener('click', handleAutoScroll);
    const stopScrollBtn = document.getElementById('stop-scroll-btn');
    if(stopScrollBtn) stopScrollBtn.addEventListener('click', handleStopScroll);
    bulkDeleteBtn.addEventListener('click', handleBulkDelete);
    
    searchInput.addEventListener('input', debounce(loadProducts, 500));
    sortSelect.addEventListener('change', loadProducts);
    exportBtn.addEventListener('click', handleExport);

    // ── Toast ──────────────────────────────────────────────────
    function showToast(message, type = 'success') {
        const toast = document.createElement('div');
        toast.className = `toast ${type}`;
        const icon = type === 'success' ? 'fa-check-circle' : 'fa-exclamation-circle';
        toast.innerHTML = `<i class="fas ${icon}"></i><span>${message}</span>`;
        toastContainer.appendChild(toast);
        setTimeout(() => {
            toast.style.animation = 'slideOut 0.3s forwards';
            setTimeout(() => toast.remove(), 300);
        }, 4000);
    }

    // ── Ping Interval ──────────────────────────────
    function startPingInterval() {
        setInterval(async () => {
            try {
                await fetch('/api/ping', { method: 'POST' });
            } catch (err) {
                console.log('Ping to server failed, trying again...');
            }
        }, 3000);
    }

    // ── Start Browser (fire-and-forget + polling) ─────────────
    async function handleStartBrowser() {
        const url = urlInput.value.trim();
        if (!url) { showToast('Please enter a valid URL', 'error'); return; }
        try { new URL(url); } catch { showToast('Invalid URL', 'error'); return; }

        // إيقاف أي استطلاع سابق للمتصفح
        if (browserPollingInterval) {
            clearInterval(browserPollingInterval);
            browserPollingInterval = null;
        }

        startBrowserBtn.disabled = true;
        showToast('Launching browser...');

        try {
            const res = await fetch('/api/start_browser', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ url })
            });
            const data = await res.json();

            if (data.status === 'pending') {
                pollBrowserStatus();
            } else if (data.status === 'success') {
                onBrowserReady(data.message || 'Browser opened successfully');
            } else {
                showToast(data.error || 'Failed to start browser', 'error');
                startBrowserBtn.disabled = false;
            }
        } catch {
            showToast('Failed to connect to server', 'error');
            startBrowserBtn.disabled = false;
        }
    }

    function pollBrowserStatus() {
        // إيقاف أي استطلاع سابق مرة أخرى للتأكيد
        if (browserPollingInterval) clearInterval(browserPollingInterval);
        
        const timeoutId = setTimeout(() => {
            clearInterval(browserPollingInterval);
            browserPollingInterval = null;
            showToast('Browser took too long to open. Please try again.', 'error');
            startBrowserBtn.disabled = false;
        }, 60000);

        browserPollingInterval = setInterval(async () => {
            try {
                const res = await fetch('/api/browser_status');
                const data = await res.json();

                if (data.status === 'ready') {
                    clearInterval(browserPollingInterval);
                    clearTimeout(timeoutId);
                    browserPollingInterval = null;
                    onBrowserReady(data.message || 'Browser opened successfully');
                } else if (data.status === 'error') {
                    clearInterval(browserPollingInterval);
                    clearTimeout(timeoutId);
                    browserPollingInterval = null;
                    showToast(data.message || 'Error opening browser', 'error');
                    startBrowserBtn.disabled = false;
                }
            } catch {
                clearInterval(browserPollingInterval);
                clearTimeout(timeoutId);
                browserPollingInterval = null;
                showToast('Lost connection to server', 'error');
                startBrowserBtn.disabled = false;
            }
        }, 1000);
    }

    function onBrowserReady(message) {
        showToast(message);
        interactiveControls.classList.remove('hidden');
        startBrowserBtn.classList.add('hidden');
    }

    // ── Extract Single Page ───────────────────────────────────
    async function handleExtractPage() {
        extractPageBtn.disabled = true;
        showLoading('Extracting current page...');

        try {
            const res = await fetch('/api/extract_current_page', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ url: urlInput.value })
            });
            const data = await res.json();
            if (res.ok) {
                showToast(`Extracted ${data.items_found} products from this page`);
                loadProducts();
                loadStats();
            } else {
                showToast(data.error || 'An error occurred', 'error');
            }
        } catch {
            showToast('Connection failed. Is the browser open?', 'error');
        } finally {
            extractPageBtn.disabled = false;
            hideLoading();
        }
    }

    // ── Auto Extract (background with polling) ────────────────
    async function handleAutoExtract() {
        if (!confirm('Auto-extract all pages? The program will automatically click Next until the end.')) return;
        startBackgroundTask('auto_extract', { max_pages: 500 });
    }

    // ── Auto Scroll (background with polling) ─────────────────
    async function handleAutoScroll() {
        if (!confirm('Start Auto Scroll? The program will scroll down automatically and won\'t stop until you click Stop.')) return;
        startBackgroundTask('auto_scroll');
    }

    // ── Generic background task starter ───────────────────────
    async function startBackgroundTask(mode, extraData = {}) {
        autoExtractBtn.disabled = true;
        extractPageBtn.disabled = true;
        const autoScrollBtn = document.getElementById('auto-scroll-btn');
        const stopBtn = document.getElementById('stop-scroll-btn');
        
        if (mode === 'auto_extract') {
            autoExtractBtn.classList.add('hidden');
        } else if (mode === 'auto_scroll' && autoScrollBtn) {
            autoScrollBtn.classList.add('hidden');
        }
        stopBtn.classList.remove('hidden');
        stopBtn.disabled = false;
        stopBtn.innerHTML = '<i class="fas fa-stop-circle"></i> Stop Extraction & Save';

        showLoading(mode === 'auto_extract' ? 'Starting auto extraction...' : 'Starting auto scroll...');

        const endpoint = mode === 'auto_extract' ? '/api/auto_extract' : '/api/auto_scroll';
        const body = { url: urlInput.value, ...extraData };

        try {
            const res = await fetch(endpoint, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body)
            });
            const data = await res.json();
            if (res.ok && data.task_id) {
                startPolling(data.task_id, mode);
            } else {
                showToast(data.error || 'Failed to start task', 'error');
                resetAutoButtons();
            }
        } catch {
            showToast('Connection failed. Is the browser open?', 'error');
            resetAutoButtons();
        }
    }

    // ── Polling ──────────────────────────────────────────────
    function startPolling(taskId, mode) {
        stopPolling();
        activeTaskId = taskId;
        pollingInterval = setInterval(async () => {
            try {
                const res = await fetch(`/api/task_status/${taskId}`);
                const task = await res.json();
                if (!res.ok) {
                    clearInterval(pollingInterval);
                    showToast('Lost connection to task', 'error');
                    resetAutoButtons();
                    return;
                }
                if (task.status === 'completed') {
                    clearInterval(pollingInterval);
                    updateLoadingText('Extraction completed!');
                    showToast(task.message || 'Task completed');
                    loadProducts();
                    loadStats();
                    resetAutoButtons();
                } else if (task.status === 'error') {
                    clearInterval(pollingInterval);
                    showToast(task.message || 'Task error', 'error');
                    resetAutoButtons();
                } else {
                    const percent = task.progress || 0;
                    updateLoadingText(`Extracting... ${percent}%`);
                    const progressBar = document.getElementById('progress-bar');
                    if (progressBar) progressBar.style.width = percent + '%';
                }
            } catch {
                clearInterval(pollingInterval);
                showToast('Connection lost during task', 'error');
                resetAutoButtons();
            }
        }, 1500);
    }

    function stopPolling() {
        if (pollingInterval) {
            clearInterval(pollingInterval);
            pollingInterval = null;
        }
        activeTaskId = null;
        const progressBar = document.getElementById('progress-bar');
        if (progressBar) progressBar.style.width = '0%';
    }

    function resetAutoButtons() {
        stopPolling();
        hideLoading();
        autoExtractBtn.disabled = false;
        extractPageBtn.disabled = false;
        const autoScrollBtn = document.getElementById('auto-scroll-btn');
        const stopBtn = document.getElementById('stop-scroll-btn');
        autoExtractBtn.classList.remove('hidden');
        if (autoScrollBtn) autoScrollBtn.classList.remove('hidden');
        stopBtn.classList.add('hidden');
        stopBtn.innerHTML = '<i class="fas fa-stop-circle"></i> Stop Extraction & Save';
    }

    // ── Stop Scrolling ────────────────────────────────────────
    async function handleStopScroll() {
        const stopBtn = document.getElementById('stop-scroll-btn');
        if(stopBtn) {
            stopBtn.disabled = true;
            stopBtn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Stopping...';
        }
        try {
            const res = await fetch('/api/stop_scraping', { method: 'POST' });
            if (res.ok) {
                showToast('Stopping. Please wait for final extraction...');
            } else {
                showToast('Failed to send stop command', 'error');
                if(stopBtn) {
                    stopBtn.disabled = false;
                    stopBtn.innerHTML = '<i class="fas fa-stop-circle"></i> Stop Extraction & Save';
                }
            }
        } catch {
            showToast('Failed to connect to server to stop scraping', 'error');
            if(stopBtn) {
                stopBtn.disabled = false;
                stopBtn.innerHTML = '<i class="fas fa-stop-circle"></i> Stop Extraction & Save';
            }
        }
    }

    // ── Bulk Delete ───────────────────────────────────────────
    async function handleBulkDelete() {
        if (selectedIds.size === 0) return;
        if (!confirm(`Are you sure you want to delete ${selectedIds.size} products?`)) return;

        try {
            const res = await fetch('/api/products/bulk_delete', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ ids: Array.from(selectedIds) })
            });
            const data = await res.json();
            if (res.ok) {
                showToast(`Successfully deleted ${data.deleted_count} products`);
                selectedIds.clear();
                updateBulkDeleteBtn();
                loadProducts();
                loadStats();
            } else {
                showToast(data.error || 'An error occurred', 'error');
            }
        } catch {
            showToast('An error occurred while deleting', 'error');
        }
    }

    // ── Delete All ────────────────────────────────────────────
    const deleteAllBtn = document.getElementById('delete-all-btn');
    if (deleteAllBtn) {
        deleteAllBtn.addEventListener('click', async () => {
            if (!confirm('Are you sure you want to delete all data? This cannot be undone!')) return;
            try {
                const res = await fetch('/api/products/all', { method: 'DELETE' });
                const data = await res.json();
                if (res.ok) {
                    // استخدام رسالة واضحة بدلاً من deleted_count النصي
                    showToast(data.message || 'All data cleared successfully');
                    selectedIds.clear();
                    updateBulkDeleteBtn();
                    loadProducts();
                    loadStats();
                } else {
                    showToast(data.error || 'An error occurred', 'error');
                }
            } catch {
                showToast('An error occurred while clearing data', 'error');
            }
        });
    }

    function updateBulkDeleteBtn() {
        selectedCountSpan.textContent = selectedIds.size;
        if (selectedIds.size > 0) {
            bulkDeleteBtn.classList.remove('hidden');
        } else {
            bulkDeleteBtn.classList.add('hidden');
        }
    }

    function toggleSelect(id, checkbox) {
        if (checkbox.checked) {
            selectedIds.add(id);
        } else {
            selectedIds.delete(id);
        }
        updateBulkDeleteBtn();
    }

    // ── Load Products ────────────────────────────────────────
    async function loadProducts() {
        const search = searchInput.value.trim();
        const sortBy = sortSelect.value;
        try {
            const res = await fetch(`/api/products?search=${encodeURIComponent(search)}&sort_by=${sortBy}`);
            const products = await res.json();
            renderProducts(products);
        } catch (err) {
            console.error('Error loading products:', err);
        }
    }

    function renderProducts(products) {
        productsGrid.innerHTML = '';

        if (products.length === 0) {
            productsGrid.innerHTML = `
                <div class="glass-panel" style="grid-column: 1 / -1; text-align: center; padding: 3rem;">
                    <i class="fas fa-box-open" style="font-size: 3rem; color: var(--text-secondary); margin-bottom: 1rem;"></i>
                    <p style="color: var(--text-secondary); font-size: 1.2rem;">No products yet. Open the browser and extract a page.</p>
                </div>`;
            return;
        }

        products.forEach(function(product) {
            const date = new Date(product.date_added).toLocaleDateString('en-US');
            const hasImage = product.image_url && product.image_url.length > 5;
            const checked = selectedIds.has(product.id) ? 'checked' : '';

            const card = document.createElement('div');
            card.className = 'product-card';
            if (selectedIds.has(product.id)) card.classList.add('selected');

            const imgHtml = hasImage
                ? '<img src="' + product.image_url + '" alt="' + product.title.replace(/"/g, '&quot;') + '" class="product-image" loading="lazy" referrerpolicy="no-referrer"><div class="product-image-placeholder" style="display:none;"><i class="fas fa-image"></i></div>'
                : '<div class="product-image-placeholder"><i class="fas fa-image"></i></div>';

            const stockColor = product.stock_status === 'In Stock' ? '#4caf50' : (product.stock_status === 'Out of Stock' ? '#f44336' : '#9e9e9e');
            const stockText = product.stock_status === 'In Stock' ? 'In Stock' : (product.stock_status === 'Out of Stock' ? 'Out of Stock' : 'Unknown');

            card.innerHTML =
                '<div class="card-select-overlay">' +
                    '<input type="checkbox" class="product-checkbox" data-id="' + product.id + '" ' + checked + '>' +
                '</div>' +
                imgHtml +
                '<div class="product-details">' +
                    '<h4 class="product-title" title="' + product.title.replace(/"/g, '&quot;') + '">' + product.title + '</h4>' +
                    '<div class="product-price">' + product.price + '</div>' +
                    '<div class="product-meta">' +
                        '<span><i class="fas fa-globe"></i> ' + product.source_domain + '</span>' +
                        '<span><i class="far fa-calendar-alt"></i> ' + date + '</span>' +
                    '</div>' +
                    '<p class="product-stock" style="margin-top:5px;margin-bottom:5px;font-weight:bold;font-size:12px;color:' + stockColor + '">' +
                        '<i class="fas fa-box"></i> ' + stockText +
                    '</p>' +
                    '<div class="product-actions">' +
                        '<a href="' + product.product_url + '" target="_blank" class="btn-sm btn-visit">' +
                            '<i class="fas fa-external-link-alt"></i> Visit' +
                        '</a>' +
                        '<button class="btn-sm btn-delete" data-id="' + product.id + '">' +
                            '<i class="fas fa-trash"></i>' +
                        '</button>' +
                    '</div>' +
                '</div>';

            productsGrid.appendChild(card);

            if (hasImage) {
                const img = card.querySelector('.product-image');
                const placeholder = card.querySelector('.product-image-placeholder');
                img.addEventListener('error', function() {
                    img.style.display = 'none';
                    placeholder.style.display = 'flex';
                });
            }

            const cb = card.querySelector('.product-checkbox');
            cb.addEventListener('change', function() {
                toggleSelect(product.id, cb);
                card.classList.toggle('selected', cb.checked);
            });

            const delBtn = card.querySelector('.btn-delete');
            delBtn.addEventListener('click', function() {
                deleteProduct(product.id);
            });
        });
    }

    // ── Stats ─────────────────────────────────────────────────
    async function loadStats() {
        try {
            const res = await fetch('/api/stats');
            const stats = await res.json();
            animateValue(totalProducts, parseInt(totalProducts.innerText) || 0, stats.total_products, 1000);
            animateValue(totalSources, parseInt(totalSources.innerText) || 0, stats.total_sources, 1000);
            animateValue(totalSessions, parseInt(totalSessions.innerText) || 0, stats.total_sessions, 1000);
        } catch (err) {
            console.error('Error loading stats:', err);
        }
    }

    function handleExport() {
        window.location.href = '/api/export';
        showToast('Downloading Excel file...');
    }

    window.deleteProduct = async function(id) {
        if (!confirm('Are you sure you want to delete this product?')) return;
        try {
            const res = await fetch(`/api/products/${id}`, { method: 'DELETE' });
            if (res.ok) {
                showToast('Deleted successfully');
                selectedIds.delete(id);
                updateBulkDeleteBtn();
                loadProducts();
                loadStats();
            }
        } catch {
            showToast('An error occurred while deleting', 'error');
        }
    };

    function deleteProduct(id) {
        window.deleteProduct(id);
    }

    // ── UI Helpers ─────────────────────────────────────────────
    function showLoading(text) {
        loadingText.textContent = text;
        loadingIndicator.classList.remove('hidden');
        const progressBar = document.getElementById('progress-bar');
        if (progressBar) progressBar.style.width = '0%';
    }

    function hideLoading() {
        loadingIndicator.classList.add('hidden');
        const progressBar = document.getElementById('progress-bar');
        if (progressBar) progressBar.style.width = '0%';
    }

    function updateLoadingText(text) {
        loadingText.textContent = text;
    }

    // ── Utilities ─────────────────────────────────────────────
    function debounce(func, wait) {
        let timeout;
        return function(...args) {
            clearTimeout(timeout);
            timeout = setTimeout(() => func(...args), wait);
        };
    }

    function animateValue(obj, start, end, duration) {
        let startTs = null;
        const step = (ts) => {
            if (!startTs) startTs = ts;
            const progress = Math.min((ts - startTs) / duration, 1);
            obj.innerHTML = Math.floor(progress * (end - start) + start);
            if (progress < 1) window.requestAnimationFrame(step);
        };
        window.requestAnimationFrame(step);
    }
});