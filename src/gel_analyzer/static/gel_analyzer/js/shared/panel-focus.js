/* One expanded workspace for the two standalone pages. Keep the actual panels,
 * their event handlers, selection and controls together. No cloned IDs. */
(function (global) {
    'use strict';
    const WB = global.GelAnalyzer.Workbench;

    // Offsets are fractions of the extra width/height. They survive both
    // switching the adjacent panel and re-rendering a full comparison gel.
    function enableGelZoom(panel) {
        const controls = panel.querySelector('.dm-gel-zoom');
        const output = controls.querySelector('output');
        const less = controls.querySelector('[data-zoom="out"]');
        const more = controls.querySelector('[data-zoom="in"]');
        const abort = new AbortController();
        const signal = abort.signal;
        let zoom = 1, x = 0, y = 0, drag = null, dragged = false;
        const clamp = n => Math.min(1, Math.max(-1, n));
        function render() {
            if (zoom === 1) x = y = 0;
            less.disabled = zoom === 1;
            more.disabled = zoom === 6;
            output.textContent = Math.round(100 * zoom) + '%';
            panel.classList.toggle('dm-zoomed', zoom > 1);
            // Comparison already draws each gel at native resolution. Its
            // click handler maps the displayed canvas rect to native pixels.
            panel.style.setProperty('--gel-scale', zoom);
            panel.style.setProperty('--gel-x', (zoom - 1) * 50 * x + '%');
            panel.style.setProperty('--gel-y', (zoom - 1) * 50 * y + '%');
            panel.dispatchEvent(new CustomEvent('ga:gel-zoom', { detail: { zoom, x, y } }));
        }
        controls.addEventListener('click', event => {
            const button = event.target.closest('[data-zoom]');
            if (!button) return;
            const key = button.dataset.zoom;
            zoom = key === 'fit' ? 1 : Math.min(6, Math.max(1, zoom + (key === 'in' ? 0.5 : -0.5)));
            render();
        }, { signal });
        controls.addEventListener('keydown', event => {
            if (zoom === 1 || !['ArrowRight', 'ArrowLeft', 'ArrowUp', 'ArrowDown'].includes(event.key)) return;
            event.preventDefault();
            event.stopPropagation();
            if (event.key === 'ArrowLeft') x = clamp(x + 0.2);
            if (event.key === 'ArrowRight') x = clamp(x - 0.2);
            if (event.key === 'ArrowUp') y = clamp(y + 0.2);
            if (event.key === 'ArrowDown') y = clamp(y - 0.2);
            render();
        }, { signal });
        panel.addEventListener('pointerdown', event => {
            dragged = false;
            if (zoom === 1 || event.button !== 0 || !event.isPrimary ||
                !event.target.matches('.dm-gel-canvas, .dm-magnified-gel-canvas')) return;
            const canvas = event.target;
            drag = { id: event.pointerId, startX: event.clientX, startY: event.clientY,
                x, y, width: canvas.clientWidth, height: canvas.clientHeight };
            canvas.setPointerCapture(event.pointerId);
        }, { signal });
        panel.addEventListener('pointermove', event => {
            if (!drag || drag.id !== event.pointerId) return;
            const dx = event.clientX - drag.startX, dy = event.clientY - drag.startY;
            if (!dragged && Math.hypot(dx, dy) < 4) return;
            dragged = true;
            x = clamp(drag.x + 2 * dx / (drag.width * (zoom - 1)));
            y = clamp(drag.y + 2 * dy / (drag.height * (zoom - 1)));
            render();
        }, { signal });
        panel.addEventListener('lostpointercapture', () => { drag = null; }, { signal });
        panel.addEventListener('click', event => {
            if (dragged && event.target.matches('canvas')) {
                event.stopPropagation();
                dragged = false;
            }
        }, { capture: true, signal });
        render();
        return () => {
            abort.abort();
            zoom = 1;
            render();
            controls.remove();
        };
    }

    class PanelFocus {
        constructor({ getState, comparison = false }) {
            this.getState = getState;
            this.comparison = comparison;
            this.activePanel = null;
            this.companion = null;
            this.bookmarks = new Map();
            this.overlay = document.getElementById('panel-magnify-overlay');
            this.content = document.getElementById('magnify-content');
            this.closeBtn = document.getElementById('magnify-close');
            this.app = document.querySelector('.dm-app');
            const control = key => this.overlay.querySelector('[data-focus="' + key + '"]');
            this.lane = control('lane');
            this.previous = control('previous');
            this.next = control('next');
            this.pair = control('pair');
            this.pin = control('pin');
            this.pinned = null;
            this.previous.addEventListener('click', () => this.select(this.lane.selectedIndex - 1));
            this.next.addEventListener('click', () => this.select(this.lane.selectedIndex + 1));
            this.lane.addEventListener('change', () => this.select(this.lane.selectedIndex));
            this.pair.addEventListener('change', () => this.pairWith(this.pair.value));
            this.pin.addEventListener('click', () => {
                this.pinTrace(this.pinned === null ? this.choices[this.lane.selectedIndex] : null);
            });
            this.closeBtn.addEventListener('click', () => this.collapse());
            this.overlay.addEventListener('click', event => {
                if (event.target === this.overlay) this.collapse();
            });
            document.addEventListener('keydown', event => {
                if (!this.activePanel || event.defaultPrevented || (event.target !== document.body && !this.overlay.contains(event.target))) return;
                if (event.key === 'Escape') {
                    event.preventDefault();
                    this.collapse();
                }
            });
        }

        // Re-evaluate the live state after an assay switch. Option values are
        // indices, preserving the underlying numeric lane or composite sample ID.
        populate() {
            const state = this.getState();
            this.choices = this.comparison
                ? state.getSamples().map(s => ({ id: s.sampleId, name: s.label || 'Sample' }))
                : state.getAllLanes().map(lane => {
                    const label = 'Lane ' + lane.lane_number;
                    const name = lane.sample_name;
                    if (!name || name === label) return { id: lane.id, name: label };
                    return { id: lane.id, name: name.startsWith(label + ' ') ? name : label + ' · ' + name };
                });
            this.lane.replaceChildren(...this.choices.map((item, index) => new Option(item.name, index)));
            this.lane.parentElement.hidden = !this.choices.length;
            this.sync();
        }

        sync() {
            if (!this.activePanel) return;
            const state = this.getState();
            if (this.pinned && !state.isTraceVisible(this.pinned.id)) return this.pinTrace(null);
            const id = this.comparison ? state.selectedSampleId : state.selectedLaneId;
            const index = this.choices.findIndex(item => item.id === id);
            this.lane.selectedIndex = index;
            this.lane.title = this.choices[index]?.name || 'Choose a lane';
            this.previous.disabled = index < 1;
            this.next.disabled = index + 1 >= this.choices.length;
            const profiles = this.comparison && this.content.querySelector('#chromatogram-container');
            this.pin.hidden = !profiles || profiles.style.display === 'none';
            this.pin.disabled = !this.pinned && (index < 0 || !profiles || !state.isTraceVisible(id)
                || !Array.from(profiles.querySelectorAll('.profile-line')).some(el => el.dataset.sampleId === String(id)));
        }

        select(index) {
            const item = this.choices[index];
            if (!item) return;
            const state = this.getState();
            if (this.comparison) state.selectSample(item.id);
            else state.selectLane(item.id);
            this.sync();
            const selector = this.comparison ? 'th.sample-col, .dm-lane-column, .ga-lst-card, .ga-lst-strip[data-key]' : '.dm-lanes-row, .dm-band-row';
            const scrolled = new Set();
            for (const el of this.content.querySelectorAll(selector)) {
                if (String(item.id) !== (el.dataset.sampleId ?? el.dataset.key ?? el.dataset.laneId)) continue;
                const panel = el.closest('.dm-panel');
                if (el.getClientRects().length && !scrolled.has(panel)) {
                    el.scrollIntoView({ block: 'nearest', inline: 'center' });
                    scrolled.add(panel);
                }
            }
        }

        // Pinning is a visual highlight only. Trace visibility and the
        // comparison's own reference lane remain untouched.
        pinTrace(item) {
            this.pinned = item || null;
            const plot = this.content.querySelector('#chromatogram-panel');
            if (plot) {
                if (item) plot.dataset.pinnedTrace = item.id;
                else delete plot.dataset.pinnedTrace;
                plot.dispatchEvent(new Event('ga:trace-pin'));
            }
            this.pin.setAttribute('aria-pressed', String(!!item));
            this.pin.querySelector('span').textContent = item ? 'Unpin · ' + item.name : 'Pin trace';
            this.pin.title = item ? 'Unpin ' + item.name : 'Keep the selected trace highlighted with a dashed line';
            this.sync();
        }

        move(panel) {
            const marker = document.createComment('panel slot');
            panel.before(marker);
            this.bookmarks.set(panel, marker);
            panel.classList.add('dm-panel-expanded');
            this.content.append(panel);
            if (panel.id === 'gel-overview-panel') {
                const controls = this.overlay.querySelector('#focus-zoom-tools').content.cloneNode(true);
                panel.querySelector('.dm-panel-actions').prepend(controls);
                this.disableZoom = enableGelZoom(panel);
            }
        }

        restore(panel) {
            if (!panel) return;
            panel.classList.remove('dm-panel-expanded');
            if (panel.id === 'gel-overview-panel') this.disableZoom();
            this.bookmarks.get(panel).replaceWith(panel);
            this.bookmarks.delete(panel);
        }

        pairWith(id) {
            if (this.companion?.id === 'chromatogram-panel') this.pinTrace(null);
            this.restore(this.companion);
            this.companion = this.panels.find(panel => panel.id === id && panel !== this.activePanel);
            if (this.companion) this.move(this.companion);
            this.content.classList.toggle('dm-focus-split', !!this.companion);
            this.sync();
            this.resize();
        }

        resize() {
            // The comparison gel also uses resize to switch between crops
            // and the full gel. Wait until both panels have their final size.
            cancelAnimationFrame(this.frame);
            this.frame = requestAnimationFrame(() => global.dispatchEvent(new Event('resize')));
        }

        expand(panel) {
            if (!panel || this.activePanel) return;
            this.panels = Array.from(this.app.querySelectorAll('.dm-main .dm-panel'));
            if (!this.panels.includes(panel)) return;
            this.trigger = panel.querySelector('.dm-panel-expand-btn');
            this.activePanel = panel;
            const title = p => p.id === 'gel-overview-panel' ? 'Gel Overview'
                : p.querySelector('.dm-panel-title')?.textContent.trim() || 'Panel';
            this.overlay.querySelector('#magnify-title').textContent = this.comparison ? 'Comparison' : 'Densitometry';
            this.pair.replaceChildren(new Option('None', ''), ...this.panels
                .filter(p => p !== panel).map(p => new Option(title(p), p.id)));
            this.move(panel);
            this.overlay.hidden = false;
            this.overlay.classList.add('active');
            this.inactive = Array.from(this.app.children).filter(el =>
                !el.inert && el.matches('header, .dm-main, #sample-comparison-app, #ga-cmp-others, #dm-lane-picker, #ga-wb-summary'));
            this.inactive.forEach(el => { el.inert = true; });
            this.populate();
            this.pinTrace(null);
            this.closeBtn.focus({ preventScroll: true });
            this.resize();
        }

        collapse() {
            if (!this.activePanel) return;
            this.pinTrace(null);
            this.restore(this.companion);
            this.restore(this.activePanel);
            this.activePanel = this.companion = null;
            this.content.classList.remove('dm-focus-split');
            this.overlay.classList.remove('active');
            this.overlay.hidden = true;
            this.inactive.forEach(el => { el.inert = false; });
            this.trigger?.focus({ preventScroll: true });
            this.resize();
        }
    }

    WB.PanelFocus = PanelFocus;
})(window);
