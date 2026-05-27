/**
 
 * Two-stage pipeline:
 *   1. POST /api/engine-gemini/generate-json
 *   2. POST /api/engine-gemini/generate-image
 * (or POST /api/engine-gemini/generate-full to do both in one call)
 */

(function () {
    const $ = (id) => document.getElementById(id);

    function token() {
        return localStorage.getItem('dnn_token');
    }

    function authHeaders() {
        const t = token();
        return t ? { 'Authorization': 'Bearer ' + t, 'Content-Type': 'application/json' }
                 : { 'Content-Type': 'application/json' };
    }

    // --- Auth gate ---
    if (!token()) {
        // main.js's loadComponents() runs after this script — make sure unauthenticated users go to login.
        window.location.href = 'login.html';
        return;
    }

    // --- State ---
    let lastPlan = null;          // structured JSON
    let lastImageUrl = null;      // /api/engine-gemini/generated/<file>
    let lastImageFile = null;     // filename only
    let lastBrief = null;         // form values used (for save)
    let lastTotalSeconds = 0;

    // --- DOM helpers ---
    function setStage(num, state) {
        const el = $(`stage-${num}`);
        if (el) el.dataset.state = state;
    }

    function showLoader(label) {
        const loader = $('image-loader');
        const lbl = $('loader-label');
        if (loader) loader.classList.remove('hidden');
        if (lbl) lbl.textContent = label;
    }

    function hideLoader() {
        const loader = $('image-loader');
        if (loader) loader.classList.add('hidden');
    }

    function showError(msg) {
        const meta = $('image-meta');
        if (meta) {
            meta.textContent = msg;
            meta.classList.remove('text-zinc-500');
            meta.classList.add('text-rose-400');
        }
        hideLoader();
    }

    function clearError() {
        const meta = $('image-meta');
        if (meta) {
            meta.classList.add('text-zinc-500');
            meta.classList.remove('text-rose-400');
        }
    }

    // --- Form serialization ---
    function readForm() {
        const numId = (id) => parseFloat($(id).value) || 0;
        const intId = (id) => parseInt($(id).value, 10) || 0;
        const boolId = (id) => $(id).checked === true;
        const useGrid = boolId('use_grid');
        return {
            plot_width: numId('plot_width'),
            plot_length: numId('plot_length'),
            use_grid: useGrid,
            grid_width: useGrid ? (intId('grid_width') || 6) : null,
            grid_height: useGrid ? (intId('grid_height') || 6) : null,
            bedrooms: intId('bedrooms'),
            master_suites: intId('master_suites'),
            bathrooms: intId('bathrooms'),
            living_areas: intId('living_areas'),
            kitchens: intId('kitchens'),
            dining_rooms: intId('dining_rooms'),
            store_rooms: intId('store_rooms'),
            open_concept: boolId('open_concept'),
            lawn: boolId('lawn'),
            garage: boolId('garage'),
            terrace: boolId('terrace'),
        };
    }

    function initGridToggle() {
        const toggle = $('use_grid');
        const panel = $('grid-options');
        if (!toggle || !panel) return;
        const sync = () => panel.classList.toggle('hidden', !toggle.checked);
        toggle.addEventListener('change', sync);
        sync();
    }

    // --- JSON pretty-printer with syntax highlight ---
    function highlightJson(obj) {
        const text = JSON.stringify(obj, null, 2)
            .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
        return text.replace(
            /("(\\u[a-zA-Z0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+\-]?\d+)?)/g,
            (match) => {
                let cls = 'n';
                if (/^"/.test(match)) cls = /:$/.test(match) ? 'k' : 's';
                else if (/true|false/.test(match)) cls = 'b';
                else if (/null/.test(match)) cls = 'b';
                return `<span class="${cls}">${match}</span>`;
            }
        );
    }

    // --- Render helpers ---
    function renderPlan(plan, planSeconds) {
        lastPlan = plan;

        const viewer = $('json-viewer');
        if (viewer) viewer.innerHTML = highlightJson(plan);

        const elements = plan.rooms_and_elements || [];
        const grid = plan.grid_dimensions || {};
        const meta = $('plan-meta');
        if (meta) {
            const seconds = planSeconds ? ` · ${planSeconds.toFixed(1)}s` : '';
            const area = plan.plot_area_sqft ? ` · ${plan.plot_area_sqft} sqft` : '';
            const warns = (plan.validation_warnings || []).length;
            const warnTxt = warns ? ` · ⚠ ${warns} warning${warns === 1 ? '' : 's'}` : ' · ✓ valid';
            meta.textContent = `${elements.length} elements · ${grid.width || '?'}×${grid.height || '?'} grid${area}${seconds}${warnTxt}`;
            meta.classList.toggle('text-amber-400', warns > 0);
            meta.classList.toggle('text-emerald-400', warns === 0);
        }

        const chipMap = {
            'Bedroom': '', 'Master Bedroom': 'master', 'Bathroom': 'bath',
            'Kitchen': 'kitchen', 'Living Room': '', 'Dining Room': '',
            'Circulation': '', 'Outdoor': 'outdoor', 'Garage': 'outdoor',
            'Storage': '', 'Functional': '', 'Door': 'opening',
            'Window': 'opening', 'Opening': 'opening',
        };
        const chips = $('plan-chips');
        if (chips) {
            chips.innerHTML = elements.map((el) => {
                const cls = chipMap[el.type] || '';
                return `<span class="room-chip ${cls}" title="${el.type} · grid ${el.grid_span?.x_start},${el.grid_span?.y_start}→${el.grid_span?.x_end},${el.grid_span?.y_end}">
                    ${el.label || el.id}
                </span>`;
            }).join('');
        }

        $('btn-copy-json').disabled = false;
        $('btn-image-only').disabled = false;
    }

    function renderImage(imageUrl, imageFile, imageSeconds, totalSeconds) {
        lastImageUrl = imageUrl;
        lastImageFile = imageFile;
        lastTotalSeconds = totalSeconds || imageSeconds || 0;

        const img = $('image-result');
        const placeholder = $('image-placeholder');
        if (img) {
            img.src = imageUrl + '?t=' + Date.now();
            img.classList.remove('hidden');
        }
        if (placeholder) placeholder.classList.add('hidden');

        const meta = $('image-meta');
        if (meta) {
            const parts = [];
            if (imageSeconds) parts.push(`render ${imageSeconds.toFixed(1)}s`);
            if (totalSeconds && totalSeconds !== imageSeconds) parts.push(`total ${totalSeconds.toFixed(1)}s`);
            meta.textContent = parts.join(' · ') || 'rendered';
        }

        $('btn-download').disabled = false;
        $('btn-save').disabled = false;
    }

    // --- API calls ---
    function handleAuthFailure(status, detail) {
        const msg = String(detail || '');
        const authProblem =
            status === 401 ||
            status === 403 ||
            /not authenticated/i.test(msg) ||
            /session expired/i.test(msg) ||
            /invalid session/i.test(msg) ||
            /not enough privileges/i.test(msg);
        if (!authProblem) return false;
        localStorage.removeItem('dnn_token');
        localStorage.removeItem('dnn_role');
        window.location.href = 'login.html';
        return true;
    }

    async function postJSON(path, body) {
        const res = await fetch(path, {
            method: 'POST',
            headers: authHeaders(),
            body: JSON.stringify(body || {}),
        });
        if (!res.ok) {
            let detail = res.statusText;
            try {
                const data = await res.json();
                detail = data.detail || detail;
            } catch (_) {}
            if (handleAuthFailure(res.status, detail)) {
                throw new Error('Session expired. Redirecting to login…');
            }
            throw new Error(detail);
        }
        return res.json();
    }

    async function fullGeneration() {
        const brief = readForm();
        lastBrief = brief;

        $('btn-generate').disabled = true;
        $('btn-json-only').disabled = true;
        $('btn-image-only').disabled = true;

        clearError();
        setStage(1, 'running');
        setStage(2, 'idle');
        showLoader('Step 1 of 2 — arranging rooms on your plot…');

        try {
            // Stage 1
            const planResp = await postJSON('/api/engine-gemini/generate-json', brief);
            renderPlan(planResp.plan, planResp.plan_seconds);
            setStage(1, 'done');

            // Stage 2
            setStage(2, 'running');
            showLoader('Step 2 of 2 — drawing your floor plan…');

            const imgResp = await postJSON('/api/engine-gemini/generate-image', {
                plan_json: planResp.plan,
            });

            renderImage(
                imgResp.image_url,
                imgResp.image_filename,
                imgResp.image_seconds,
                (planResp.plan_seconds || 0) + (imgResp.image_seconds || 0)
            );
            setStage(2, 'done');
            hideLoader();
        } catch (err) {
            console.error(err);
            const msg = String(err.message || err);
            showError(msg);
            surfaceApiWarning(msg);
            setStage($('stage-1').dataset.state === 'done' ? 2 : 1, 'error');
        } finally {
            $('btn-generate').disabled = false;
            $('btn-json-only').disabled = false;
            $('btn-image-only').disabled = !lastPlan;
        }
    }

    function surfaceApiWarning(msg) {
        const box = $('api-warning');
        const txt = $('api-warning-text');
        if (!box || !txt) return;
        if (/GEMINI_API_KEY/i.test(msg)) {
            txt.innerHTML = 'GEMINI_API_KEY is not set in <code>Backend/.env</code>. Get one at <a href="https://aistudio.google.com/apikey" target="_blank" class="underline">aistudio.google.com/apikey</a> and restart the server.';
            box.classList.remove('hidden');
        } else if (/quota|429|RESOURCE_EXHAUSTED/i.test(msg)) {
            txt.innerHTML = msg.replace(/(https?:\/\/[^\s)]+)/g, '<a href="$1" target="_blank" class="underline">$1</a>');
            box.classList.remove('hidden');
            box.classList.remove('text-amber-300', 'border-amber-500/25', 'bg-amber-500/5');
            box.classList.add('text-rose-300', 'border-rose-500/30', 'bg-rose-500/5');
        }
    }

    async function generateJsonOnly() {
        const brief = readForm();
        lastBrief = brief;
        $('btn-generate').disabled = true;
        $('btn-json-only').disabled = true;

        clearError();
        setStage(1, 'running');
        setStage(2, 'idle');
        showLoader('Working on the room layout…');

        try {
            const resp = await postJSON('/api/engine-gemini/generate-json', brief);
            renderPlan(resp.plan, resp.plan_seconds);
            setStage(1, 'done');
            hideLoader();
            $('image-meta').textContent = 'JSON ready — click "Re-render image" to render.';
        } catch (err) {
            console.error(err);
            const msg = String(err.message || err);
            showError(msg);
            surfaceApiWarning(msg);
            setStage(1, 'error');
        } finally {
            $('btn-generate').disabled = false;
            $('btn-json-only').disabled = false;
            $('btn-image-only').disabled = !lastPlan;
        }
    }

    async function rerenderImage() {
        if (!lastPlan) return;
        const brief = readForm();
        $('btn-generate').disabled = true;
        $('btn-image-only').disabled = true;

        clearError();
        setStage(2, 'running');
        showLoader('Refreshing the floor plan drawing…');

        try {
            const resp = await postJSON('/api/engine-gemini/generate-image', {
                plan_json: lastPlan,
            });
            renderImage(resp.image_url, resp.image_filename, resp.image_seconds, resp.image_seconds);
            setStage(2, 'done');
            hideLoader();
        } catch (err) {
            console.error(err);
            const msg = String(err.message || err);
            showError(msg);
            surfaceApiWarning(msg);
            setStage(2, 'error');
        } finally {
            $('btn-generate').disabled = false;
            $('btn-image-only').disabled = false;
        }
    }

    async function saveLayout() {
        if (!lastImageFile || !lastBrief) return;
        const btn = $('btn-save');
        btn.disabled = true;
        const original = btn.innerHTML;
        btn.innerHTML = '<i data-lucide="loader-2" class="w-3.5 h-3.5 animate-spin"></i> Saving…';
        if (typeof lucide !== 'undefined') lucide.createIcons();

        try {
            await postJSON('/api/engine-gemini/save-layout', {
                plot_width: lastBrief.plot_width,
                plot_length: lastBrief.plot_length,
                master_suites: lastBrief.master_suites,
                bedrooms: lastBrief.bedrooms,
                bathrooms: lastBrief.bathrooms,
                living_areas: lastBrief.living_areas,
                kitchens: lastBrief.kitchens,
                dining_rooms: lastBrief.dining_rooms,
                store_rooms: lastBrief.store_rooms,
                garage: !!lastBrief.garage,
                lawn: !!lastBrief.lawn,
                image_filename: lastImageFile,
                generation_time: lastTotalSeconds,
                status: 'generated',
            });
            btn.innerHTML = '<i data-lucide="check" class="w-3.5 h-3.5"></i> Saved';
            if (typeof lucide !== 'undefined') lucide.createIcons();
            setTimeout(() => {
                btn.innerHTML = original;
                btn.disabled = false;
                if (typeof lucide !== 'undefined') lucide.createIcons();
            }, 1800);
        } catch (err) {
            console.error(err);
            btn.innerHTML = original;
            btn.disabled = false;
            if (typeof lucide !== 'undefined') lucide.createIcons();
            alert('Save failed: ' + (err.message || err));
        }
    }

    function downloadImage() {
        if (!lastImageUrl) return;
        const a = document.createElement('a');
        a.href = lastImageUrl;
        a.download = lastImageFile || 'naqsha-blueprint.png';
        document.body.appendChild(a);
        a.click();
        a.remove();
    }

    function copyJson() {
        if (!lastPlan) return;
        navigator.clipboard.writeText(JSON.stringify(lastPlan, null, 2)).then(() => {
            const btn = $('btn-copy-json');
            const original = btn.innerHTML;
            btn.innerHTML = '<i data-lucide="check" class="w-3.5 h-3.5"></i> Copied';
            if (typeof lucide !== 'undefined') lucide.createIcons();
            setTimeout(() => {
                btn.innerHTML = original;
                if (typeof lucide !== 'undefined') lucide.createIcons();
            }, 1500);
        });
    }

    // --- Health probe (warn early if API key missing) ---
    async function checkHealth() {
        try {
            const res = await fetch('/api/engine-gemini/health');
            if (!res.ok) return;
            const data = await res.json();
            const ml = $('model-line');
            if (ml) ml.textContent = `plan: ${data.plan_model} · image: ${data.image_model}`;
            if (!data.configured) {
                $('api-warning').classList.remove('hidden');
                $('btn-generate').disabled = true;
                $('btn-json-only').disabled = true;
                const meta = $('image-meta');
                if (meta) meta.textContent = 'GEMINI_API_KEY missing — see warning below.';
            }
        } catch (_) {
            // Silent — health probe is best-effort.
        }
    }

    // --- Wire up ---
    document.addEventListener('DOMContentLoaded', () => {
        initGridToggle();
        $('btn-generate').addEventListener('click', fullGeneration);
        $('btn-json-only').addEventListener('click', generateJsonOnly);
        $('btn-image-only').addEventListener('click', rerenderImage);
        $('btn-save').addEventListener('click', saveLayout);
        $('btn-download').addEventListener('click', downloadImage);
        $('btn-copy-json').addEventListener('click', copyJson);
        checkHealth();
    });
})();
