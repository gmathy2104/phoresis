// Run: node gel_analyzer/static/gel_analyzer/js/gel-viewer/__tests__/batch-save.test.js
//
// Save sends what waits in the editor in one order: the lanes drawn, the lane edits, the lane deletions, the bands
// drawn (each in its lane, under the lane's server id when this save created it), the band edits, the band
// deletions. What never reached the server (a temp_ id) is not deleted there. When a call fails half way, what the
// server already has has left the pending changes: saving again does not create it twice. The real _batchSave runs
// on a real StateManager; only the edges are stubbed (the API client, the SVG, the messages).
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

function editor({ failOn = null } = {}) {
    const eventBus = new EventBus();
    const sm = new StateManager({ analysisId: 'a1', eventBus });
    const calls = [];
    const messages = [];
    let nextId = 100;
    const state = { failOn };
    const api = (name) => async (...args) => {
        if (state.failOn === name) throw new Error('offline');
        calls.push([name, ...args.map((arg) => (arg && arg.id !== undefined ? arg.id : arg))]);
        return { id: nextId++ };
    };
    const app = Object.create(App.prototype);
    Object.assign(app, {
        stateManager: sm,
        eventBus,
        svg: { findOne: () => null },
        apiClient: {
            createLane: api('createLane'), updateLanesBulk: api('updateLanesBulk'),
            deleteLanesBulk: api('deleteLanesBulk'), createBand: api('createBand'),
            updateBand: api('updateBand'), deleteBand: api('deleteBand'),
        },
        readout: { referenceLaneId: 3 },
        renderer: { setReferenceLane: (id) => calls.push(['setReferenceLane', id]) },
        selectedId: 'temp_lane',
        _showMessage: (message) => messages.push(message),
        _showLoading() {}, _hideLoading() {}, _refreshStatus() {}, _scheduleReadingRefresh() {},
    });
    return { sm, app, calls, messages, state };
}

function pendingWork(sm) {
    const lane = { id: 'temp_lane', lane_number: 1, x: 0, y: 0, width: 40, height: 300, bands: [], _isNew: true };
    sm.setLane(lane.id, lane);
    sm.trackLaneCreation(lane.id, lane);
    for (const id of [1, 3]) sm.setLane(id, { id, lane_number: id + 1, x: id * 50, y: 0, width: 40, height: 300 });
    sm.trackLaneUpdate(1, { width: 44 });
    sm.trackLaneDeletion(3);
    sm.trackLaneDeletion('temp_never_saved');
    const band = { id: 'temp_band', _parentLaneId: 'temp_lane', lane_id: 'temp_lane', position_y: 50, _isNew: true };
    sm.setBand(band.id, band);
    sm.trackBandCreation(band.id, band);
    sm.setBand('b1', { id: 'b1', lane_id: 1, position_y: 10 });
    sm.trackBandUpdate('b1', { position_y: 12 });
    sm.trackBandDeletion('b2');
    sm.trackBandDeletion('temp_never_saved_band');
}

async function testSaveSendsEverythingInOrderAndTheNewBandGoesInItsNewLane() {
    const { sm, app, calls, messages } = editor();
    let completed = 0;
    app.eventBus.on(Events.SAVE_COMPLETED, () => completed++);
    pendingWork(sm);

    await app._batchSave();

    assert.deepStrictEqual(calls, [
        ['createLane', 'temp_lane'],
        ['updateLanesBulk', [{ id: 1, width: 44 }]],
        ['deleteLanesBulk', [3]],
        ['setReferenceLane', null],  // the reference lane was deleted: the server nulled it, the editor follows
        ['createBand', 100, 'temp_band'],  // in the lane this save created, under its server id
        ['updateBand', 'b1', { position_y: 12 }],
        ['deleteBand', 'b2'],
    ]);
    assert.strictEqual(app.readout.referenceLaneId, null);
    assert.strictEqual(sm.getLane('temp_lane'), undefined);
    assert.strictEqual(sm.getLane(100)._isNew, false);
    assert.strictEqual(sm.getBand(103)._isNew, false);
    assert.strictEqual(app.selectedId, 100, 'the selection follows the lane to its server id');
    assert.strictEqual(sm.isDirty, false);
    assert.deepStrictEqual(messages, ['All changes saved successfully']);
    assert.strictEqual(completed, 1);
}

async function testASaveThatFailsHalfWayDoesNotCreateTwiceOnRetry() {
    const { sm, app, calls, messages, state } = editor({ failOn: 'createBand' });
    pendingWork(sm);
    const consoleError = console.error;
    console.error = () => {};
    try {
        await app._batchSave();
    } finally {
        console.error = consoleError;
    }
    assert.deepStrictEqual(messages, ['Save failed: offline']);
    assert.strictEqual(sm.isDirty, true);
    assert.deepStrictEqual(calls.map((call) => call[0]),
        ['createLane', 'updateLanesBulk', 'deleteLanesBulk', 'setReferenceLane']);

    state.failOn = null;
    calls.length = 0;
    await app._batchSave();
    assert.deepStrictEqual(calls, [
        ['createBand', 100, 'temp_band'],
        ['updateBand', 'b1', { position_y: 12 }],
        ['deleteBand', 'b2'],
    ], 'the lane and the lane edits already reached the server: only the rest is sent');
    assert.strictEqual(sm.isDirty, false);
}

async function testNothingToSaveSaysSo() {
    const { app, calls, messages } = editor();
    await app._batchSave();
    assert.deepStrictEqual(calls, []);
    assert.deepStrictEqual(messages, ['No changes to save']);
}

(async () => {
    const tests = [
        testSaveSendsEverythingInOrderAndTheNewBandGoesInItsNewLane,
        testASaveThatFailsHalfWayDoesNotCreateTwiceOnRetry,
        testNothingToSaveSaysSo,
    ];
    for (const test of tests) {
        await test();
        console.log(`ok  ${test.name}`);
    }
})().catch((error) => { console.error(error); process.exit(1); });
