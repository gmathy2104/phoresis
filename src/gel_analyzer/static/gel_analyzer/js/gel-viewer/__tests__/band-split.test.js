// Run: node gel_analyzer/static/gel_analyzer/js/gel-viewer/__tests__/band-split.test.js
//
// Splitting a band at a height (the Split tool): the polygon is cut in two at that line, a saved band is split by one
// POST and the editor reloads, a band not saved yet is split locally and waits for Save, and a CALIBRATION band asks
// first because its calibration point is lost. The real _splitBand runs on a real StateManager; only the edges are
// stubbed (the dialog's answer, the API client, the SVG renderer, the toasts, the tool manager).
const assert = require('assert');

Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: { getItem: () => null, setItem() {}, removeItem() {} },
});
globalThis.document = { getElementById: () => null, addEventListener() {} };
globalThis.window = globalThis;

require('../event-bus.js');
require('../state-manager.js');
require('../gel-viewer.js');
const { EventBus, Events, StateManager, App } = window.GelViewer;

const RECT = [[10, 100], [50, 100], [50, 140], [10, 140]];

function editor({ answer = true, modal = true, splitBand = async () => ({ upper: { id: 11 }, lower: { id: 12 } }) } = {}) {
    const eventBus = new EventBus();
    const sm = new StateManager({ analysisId: 'a1', eventBus });
    const log = [];
    eventBus.on(Events.DATA_RELOAD_REQUESTED, () => log.push(['reload']));
    const toast = (kind) => (m) => log.push(['toast', kind, m]);
    const app = Object.create(App.prototype);
    Object.assign(app, {
        isEditable: true,
        stateManager: sm,
        eventBus,
        confirmationManager: {
            modal: modal ? {} : null,
            show: async (options) => { log.push(['confirm', options.title]); return answer; },
        },
        apiClient: { splitBand: async (id, payload) => { log.push(['split', id, payload]); return splitBand(id, payload); } },
        renderer: {
            removeBand: (id) => log.push(['removeBand', id]),
            renderBand: (band) => log.push(['renderBand', band.id]),
        },
        toasts: {
            error: toast('error'),
            pending: (m) => { log.push(['toast', 'pending', m]); return { success: toast('success'), error: toast('error'), info: toast('info') }; },
        },
        toolManager: { setTool: (tool) => log.push(['tool', tool]) },
        _selectAnnotation: (type, id) => log.push(['select', type, id]),
    });
    return { sm, app, log };
}

function band(sm, id, extra = {}) {
    const lane = sm.getLane(7) || { id: 7, lane_number: 1, x: 0, y: 0, width: 60, height: 300, bands: [] };
    sm.setLane(7, lane);
    const b = { id, lane_id: 7, polygon: RECT.map((p) => [...p]), band_type: 'POI', label: 'A', notes: 'n', ...extra };
    sm.setBand(id, b);
    lane.bands.push(b);
    return b;
}

async function testASavedBandIsSplitByOnePostThenTheEditorReloads() {
    const { sm, app, log } = editor();
    band(sm, 5);
    await app._splitBand(5, 110);
    const [, id, payload] = log.find((entry) => entry[0] === 'split');
    assert.strictEqual(id, 5);
    assert.deepStrictEqual(payload.upper, {
        polygon: [[10, 100], [50, 100], [10, 110], [50, 110]].sort(byAngleAround(30, 105)),
        position_y: 105, bbox_x: 10, bbox_y: 100, bbox_width: 40, bbox_height: 10,
        band_type: 'POI', label: 'A (upper)', notes: 'n',
    });
    assert.deepStrictEqual(payload.lower, {
        polygon: [[50, 140], [10, 140], [10, 110], [50, 110]].sort(byAngleAround(30, 125)),
        position_y: 125, bbox_x: 10, bbox_y: 110, bbox_width: 40, bbox_height: 30,
        band_type: 'POI', label: 'A (lower)', notes: 'n',
    });
    assert.deepStrictEqual(log.filter((entry) => entry[0] !== 'split'), [
        ['toast', 'pending', 'Splitting band…'],
        ['toast', 'success', 'Band split into 2 (#11, #12)'],
        ['reload'],
        ['tool', 'select'],
    ]);
}

// The order _splitBand gives a half's points: by angle around their centroid.
function byAngleAround(cx, cy) {
    return (a, b) => Math.atan2(a[1] - cy, a[0] - cx) - Math.atan2(b[1] - cy, b[0] - cx);
}

async function testASlantedBandIsCutWhereTheLineCrossesItsEdges() {
    const { sm, app, log } = editor();
    band(sm, 5, { polygon: [[10, 100], [50, 110], [50, 150], [10, 140]], label: '', band_type: undefined });
    await app._splitBand(5, 120);
    const payload = log.find((entry) => entry[0] === 'split')[2];
    assert.deepStrictEqual(new Set(payload.upper.polygon.map(String)), new Set(['10,100', '50,110', '10,120', '50,120']));
    assert.deepStrictEqual(new Set(payload.lower.polygon.map(String)), new Set(['50,150', '10,140', '10,120', '50,120']));
    assert.strictEqual(payload.upper.label, '');
    assert.strictEqual(payload.upper.band_type, 'OTHER', 'a band without a type gives OTHER halves');
}

async function testABandNotSavedYetIsSplitLocallyAndWaitsForSave() {
    const { sm, app, log } = editor();
    const original = band(sm, 'temp_1', { _isNew: true });
    sm.trackBandCreation('temp_1', original);
    await app._splitBand('temp_1', 120);

    assert.ok(!log.some((entry) => entry[0] === 'split' || entry[0] === 'reload'), 'nothing is sent, nothing reloads');
    const halves = sm.getLane(7).bands;
    assert.strictEqual(halves.length, 2);
    assert.ok(halves.every((half) => half._isNew && half.lane_id === 7 && String(half.id).startsWith('temp_')));
    assert.deepStrictEqual(halves.map((half) => half.label), ['A (upper)', 'A (lower)']);
    assert.strictEqual(sm.getBand('temp_1'), undefined);
    assert.strictEqual(original._removed, true);
    assert.deepStrictEqual(log, [
        ['toast', 'pending', 'Splitting band…'],
        ['removeBand', 'temp_1'],
        ['renderBand', halves[0].id],
        ['renderBand', halves[1].id],
        ['toast', 'info', 'Band split (will save with lane)'],
        ['select', 'band', halves[0].id],
        ['tool', 'select'],
    ]);
}

async function testACalibrationBandAsksFirstAndItsHalvesAreOther() {
    const confirmed = editor({ answer: true });
    band(confirmed.sm, 5, { band_type: 'CALIBRATION' });
    await confirmed.app._splitBand(5, 120);
    assert.deepStrictEqual(confirmed.log[0], ['confirm', 'Split a calibration band?']);
    const payload = confirmed.log.find((entry) => entry[0] === 'split')[2];
    assert.deepStrictEqual([payload.upper.band_type, payload.lower.band_type], ['OTHER', 'OTHER']);

    for (const options of [{ answer: false }, { modal: false }]) {
        const { sm, app, log } = editor(options);
        band(sm, 5, { band_type: 'CALIBRATION' });
        await app._splitBand(5, 120);
        assert.ok(!log.some((entry) => entry[0] === 'split'), 'declined, or no dialog to ask with: nothing is split');
        assert.deepStrictEqual(log[log.length - 1], ['tool', 'select']);
    }
}

async function testWhatCannotBeSplitSaysWhy() {
    const cases = [
        [(sm) => {}, 110, 'Band not found'],
        [(sm) => band(sm, 5, { polygon: [[1, 1], [2, 2]] }), 110, 'Cannot split: invalid band polygon'],
        [(sm) => band(sm, 5), 500, 'Cannot split at this position'],
        [(sm) => band(sm, 5, { polygon: [[10, 100], [50, 100], [30, 100]] }), 100, 'Cannot split at this position'],
        [(sm) => { band(sm, 5).lane_id = null; }, 110, 'Cannot split: unknown parent lane'],
    ];
    for (const [arrange, splitY, message] of cases) {
        const { sm, app, log } = editor();
        arrange(sm);
        await app._splitBand(5, splitY);
        assert.deepStrictEqual(log, [['toast', 'error', message]], message);
    }
}

async function testAFailedSplitReloadsFromTheServer() {
    const { sm, app, log } = editor({ splitBand: async () => { throw new Error('boom'); } });
    band(sm, 5);
    const consoleError = console.error;
    console.error = () => {};
    try {
        await app._splitBand(5, 110);
    } finally {
        console.error = consoleError;
    }
    assert.deepStrictEqual(log.filter((entry) => entry[0] !== 'split'), [
        ['toast', 'pending', 'Splitting band…'],
        ['toast', 'error', 'Split failed: boom. Reloading from server…'],
        ['reload'],
        ['tool', 'select'],
    ]);
}

(async () => {
    const tests = [
        testASavedBandIsSplitByOnePostThenTheEditorReloads,
        testASlantedBandIsCutWhereTheLineCrossesItsEdges,
        testABandNotSavedYetIsSplitLocallyAndWaitsForSave,
        testACalibrationBandAsksFirstAndItsHalvesAreOther,
        testWhatCannotBeSplitSaysWhy,
        testAFailedSplitReloadsFromTheServer,
    ];
    for (const test of tests) {
        await test();
        console.log(`ok  ${test.name}`);
    }
})().catch((error) => { console.error(error); process.exit(1); });
