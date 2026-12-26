/* Context actions for the standalone workbenches. Resolve the current state
 * on demand: switching assays replaces both the panels and the sample IDs. */
(function (global) {
    'use strict';

    const GA = (global.GelAnalyzer = global.GelAnalyzer || {});
    const WB = (GA.Workbench = GA.Workbench || {});

    const find = (selector) => document.querySelector(selector);
    const reveal = (el) => el?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    const enabled = (el) => el && !el.disabled && el.getAttribute('aria-disabled') !== 'true';

    function measurementActions(menu, app, target, pointer) {
        const { state, panels } = app;
        const gel = panels.gelOverview;
        const hit = pointer && target === gel?.canvas ? gel.itemAt(pointer) : null;
        const band = hit?.band || state.getBand(target.closest('[data-band-id]')?.dataset.bandId);
        const lane = hit?.lane || state.getLane(band?.lane_id ?? Number(target.closest('[data-lane-id]')?.dataset.laneId));
        const select = () => band ? app.selectBand(band.id) : app.selectLane(lane.id);
        if (lane) {
            menu.title = 'Lane ' + lane.lane_number + (band ? ' · Band' : '');
            menu.add(band ? 'Select band' : 'Select lane', 'cursor', select);
            if (!menu.expanded) {
                menu.add('View profile', 'activity', () => {
                    select();
                    find('.dm-view-btn[data-view="electropherogram"]')?.click();
                    reveal(find('#chromatogram-panel'));
                });
            }
        }
        if (menu.expanded && menu.panel.id !== 'results-table-panel') return;
        for (const view of ['lanes', 'bands']) {
            const button = find('.dm-lanes-toggle [data-rows="' + view + '"]');
            if (!enabled(button) || button.getAttribute('aria-pressed') === 'true') continue;
            const label = view === 'bands' ? 'Show band measurements' : 'Show lane measurements';
            menu.add(label, 'table', () => {
                if (lane) select();
                button.click();
                const row = view === 'lanes' ? '.dm-lanes-row' : '.dm-band-row';
                const key = band && view === 'bands' ? 'bandId' : 'laneId';
                const id = key === 'bandId' ? band.id : lane?.id;
                const match = lane && Array.from(document.querySelectorAll(row)).find(el => el.dataset[key] === String(id));
                reveal(match || find('#results-table-panel'));
            });
        }
    }

    function comparisonActions(menu, state, target) {
        const band = state.getBand(target.closest('[data-band-id]')?.dataset.bandId);
        const id = band?.sampleId ?? target.closest('[data-sample-id]')?.dataset.sampleId
            ?? target.closest('.ga-cmp-strips [data-key]')?.dataset.key;
        const sample = state.getSamples().find(s => String(s.sampleId) === String(id));
        if (sample) {
            const { sampleId } = sample;
            menu.title = sample.label || 'Lane';
            const select = () => band ? state.selectBand(band.id) : state.selectSample(sampleId);
            menu.add(band ? 'Select band' : 'Select lane', 'cursor', select);
            const visible = state.isTraceVisible(sampleId);
            menu.add(visible ? 'Hide trace' : 'Show trace', visible ? 'eye-slash' : 'eye',
                () => state.toggleTraceVisibility(sampleId));
            if (!menu.expanded) {
                const jump = (label, icon, selector) => {
                    const match = () => Array.from(document.querySelectorAll(selector))
                        .find(el => el.dataset.sampleId === String(sampleId));
                    if (match()) menu.add(label, icon, () => {
                        select();
                        match()?.scrollIntoView({ block: 'nearest', inline: 'center' });
                    });
                };
                if (menu.panel?.id !== 'results-panel') jump('Find in table', 'table', 'th.sample-col');
                if (menu.panel?.id !== 'band-zoom-panel') jump('Find in digital gel', 'columns-gap', '.dm-lane-column');
            }
        }
        if (menu.panel?.id === 'gel-overview-panel' && !menu.expanded) {
            for (const [view, label] of [['side', 'Side by side'], ['crops', 'Lane crops']]) {
                const button = find('[data-lanes-view="' + view + '"]');
                if (enabled(button) && !button.classList.contains('active')) {
                    menu.add(label, 'layout-three-columns', () => button.click());
                }
            }
        }
    }

    function actions(app, comparison, target, pointer) {
        const expanded = !!target.closest('#magnify-content');
        const panel = expanded ? find('.dm-panel-expanded') : target.closest('.dm-panel');
        if (!panel && !target.closest('.dm-sample-card, #dm-lane-picker [data-lane-id]')) return;
        const items = [];
        const menu = {
            panel, expanded, items,
            title: panel?.querySelector('.dm-panel-title')?.textContent.trim() || 'View',
            add: (label, icon, run) => items.push({ label, icon, run }),
        };
        if (comparison) {
            const state = app.getState();
            if (!state) return;
            comparisonActions(menu, state, target);
        } else {
            measurementActions(menu, app, target, pointer);
            if (!expanded && panel?.id === 'gel-overview-panel') {
                const adjust = find('#adjust-image-btn');
                if (enabled(adjust)) menu.add('Image adjustments', 'sliders', () => adjust.click());
            }
            if (panel?.id === 'chromatogram-panel') {
                const reset = find('#zoom-reset-btn');
                const png = find('#snapshot-btn');
                if (enabled(reset) && reset.getClientRects().length) menu.add('Reset zoom', 'zoom-out', () => reset.click());
                if (enabled(png) && png.getClientRects().length) menu.add('Download PNG', 'download', () => png.click());
            }
        }
        const expand = expanded ? find('#magnify-close') : panel?.querySelector('.dm-panel-expand-btn');
        if (enabled(expand)) menu.add(expanded ? 'Restore panel' : 'Expand panel',
            expanded ? 'fullscreen-exit' : 'arrows-fullscreen', () => expand.click());
        return items.length ? menu : null;
    }

    WB.wireContextMenu = function (app, { comparison = false } = {}) {
        // Comparison moves the expanded panel outside the application root.
        const popup = document.createElement('div');
        popup.className = 'ga-wb-context';
        popup.setAttribute('role', 'menu');
        let previous, anchor, origin;

        function close(restore = false) {
            if (!popup.isConnected) return;
            popup.remove();
            anchor = null;
            if (restore && previous?.isConnected) previous.focus({ preventScroll: true });
        }

        function open(event, keyboard) {
            const target = event.target;
            if (event.defaultPrevented || !target.closest('.dm-app, #magnify-content') ||
                target.closest('input, textarea, select, a, [contenteditable], [role="dialog"], .dm-modal-overlay') ||
                (!keyboard && !global.getSelection().isCollapsed)) return;
            const menu = actions(app, comparison, target, keyboard ? null : event);
            if (!menu) return;
            event.preventDefault();
            event.stopPropagation();
            close();
            previous = document.activeElement;
            const title = document.createElement('div');
            title.textContent = title.title = menu.title;
            popup.setAttribute('aria-label', menu.title);
            popup.replaceChildren(title);
            for (const { label, icon, run } of menu.items) {
                const button = document.createElement('button');
                button.type = 'button';
                button.setAttribute('role', 'menuitem');
                button.tabIndex = -1;
                const glyph = document.createElement('i');
                glyph.className = 'bi bi-' + icon;
                glyph.setAttribute('aria-hidden', 'true');
                button.append(glyph, label);
                button.addEventListener('click', () => {
                    close(true);
                    if (target.isConnected) run();
                });
                popup.appendChild(button);
            }
            document.body.appendChild(popup);
            anchor = target;
            const rect = origin = target.getBoundingClientRect();
            const x = keyboard ? rect.left : event.clientX;
            const y = keyboard ? rect.bottom : event.clientY;
            popup.style.left = Math.max(6, Math.min(x, global.innerWidth - popup.offsetWidth - 6)) + 'px';
            popup.style.top = Math.max(6, Math.min(y, global.innerHeight - popup.offsetHeight - 6)) + 'px';
            popup.scrollTop = 0;
            popup.querySelector('button').focus({ preventScroll: true });
        }

        document.addEventListener('contextmenu', event => open(event, false));
        document.addEventListener('keydown', event => {
            if (event.key === 'ContextMenu' || (event.shiftKey && event.key === 'F10')) open(event, true);
        });
        document.addEventListener('keydown', event => {
            if (!popup.isConnected) return;
            event.stopPropagation();
            const buttons = Array.from(popup.querySelectorAll('button'));
            const index = buttons.indexOf(document.activeElement);
            if (event.key === 'Tab') return close(true);
            if (event.key === 'Escape') {
                event.preventDefault();
                return close(true);
            }
            const next = { ArrowDown: index + 1, ArrowUp: index - 1, Home: 0, End: buttons.length - 1 }[event.key];
            if (next !== undefined) {
                event.preventDefault();
                buttons[(next + buttons.length) % buttons.length].focus();
            }
        }, true);
        const dismiss = event => { if (!popup.contains(event.target)) close(); };
        document.addEventListener('pointerdown', dismiss, true);
        // A synchronized panel can finish scrolling just after this menu opens.
        // Only dismiss when the target itself moves or disappears.
        document.addEventListener('scroll', event => {
            if (!anchor || popup.contains(event.target)) return;
            const rect = anchor.getBoundingClientRect();
            if (!anchor.isConnected || rect.x !== origin.x || rect.y !== origin.y) close();
        }, true);
        global.addEventListener('resize', () => close());
        global.addEventListener('blur', () => close());
    };
})(window);
