/* Move the real editor controls, keeping shortcut bindings, review state and
 * guided-tour targets. The phone keeps its original bottom toolbar. */
(function () {
    'use strict';
    const bar = document.querySelector('.gv-toolbar');
    const main = document.querySelector('.gv-main');
    const identity = document.querySelector('.gv-wb-bar .ga-wb-row');
    if (!bar || !main || !identity) return;

    const desktop = matchMedia('(min-width: 769px)');
    const roomy = matchMedia('(min-width: 1500px) and (min-height: 840px)');
    const key = 'gelViewerToolLabels';
    const toggle = bar.querySelector('#gv-tool-labels');
    const dropdown = bar.querySelector('.gv-tool-dropdown');
    const menu = bar.querySelector('#lane-shape-menu');
    const trigger = dropdown.querySelector('.gv-dropdown-trigger');
    const area = document.createElement('div');
    area.className = 'gv-workspace';
    main.before(area);
    area.append(main);

    // Bookmarks let the three nodes go home in their original tab order.
    function movable(node) {
        const home = document.createComment('toolbar slot');
        node.before(home);
        return (parent, before = null) => parent ? parent.insertBefore(node, before) : home.after(node);
    }
    const tools = movable(bar);
    const zoom = movable(bar.querySelector('#zoom-fit').parentElement);
    const save = movable(bar.querySelector('.gv-toolbar-save'));
    let preference = null;
    try { preference = localStorage.getItem(key); } catch (_) { /* Optional. */ }

    function layoutLabels() {
        const open = preference === null ? roomy.matches : preference === 'on';
        bar.classList.toggle('gv-labelled', open);
        toggle.setAttribute('aria-expanded', String(open));
        toggle.setAttribute('aria-label', open ? 'Hide tool labels' : 'Show tool labels');
        toggle.title = toggle.getAttribute('aria-label');
        toggle.querySelector('i').className = open ? 'bi bi-chevron-bar-left' : 'bi bi-chevron-bar-right';
        placeMenu();
    }
    function layout() {
        dropdown.classList.remove('open');
        const wide = desktop.matches;
        tools(wide ? area : null, main);
        zoom(wide ? identity : null);
        save(wide ? identity : null);
        bar.setAttribute('aria-orientation', wide ? 'vertical' : 'horizontal');
        layoutLabels();
    }
    function placeMenu() {
        const open = desktop.matches && dropdown.classList.contains('open');
        trigger.setAttribute('aria-expanded', String(open));
        if (!open) return;
        const box = trigger.getBoundingClientRect();
        const edge = bar.getBoundingClientRect();
        if (box.bottom < edge.top || box.top > edge.bottom) {
            dropdown.classList.remove('open');
            return;
        }
        menu.style.left = (edge.right + 4) + 'px';
        menu.style.top = Math.max(6, Math.min(box.top, innerHeight - menu.offsetHeight - 6)) + 'px';
    }
    toggle.addEventListener('click', () => {
        preference = bar.classList.contains('gv-labelled') ? 'off' : 'on';
        try { localStorage.setItem(key, preference); } catch (_) { /* Keep it for this visit. */ }
        layoutLabels();
    });
    new MutationObserver(placeMenu).observe(dropdown, { attributes: true, attributeFilter: ['class'] });
    bar.addEventListener('scroll', placeMenu, { passive: true });
    window.addEventListener('resize', placeMenu);
    desktop.addEventListener('change', layout);
    roomy.addEventListener('change', layoutLabels);
    layout();
})();
