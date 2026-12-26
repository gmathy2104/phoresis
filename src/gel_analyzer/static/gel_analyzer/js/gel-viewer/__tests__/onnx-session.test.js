// Run with node. One VM per worker, no GPU or model files required.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const test = require('node:test');
const src = fs.readFileSync(require.resolve('../inference/onnx-session.js'), 'utf8');

function worker({ adapter = {}, failOpen, failRun, failCPU = false } = {}) {
    const calls = [];
    let loseDevice;
    const lost = new Promise(resolve => { loseDevice = resolve; });
    const ctx = vm.createContext({
        URL, console: { warn() {} },
        location: { href: 'https://local.test/inference/onnx-session.abc.js' },
        navigator: { gpu: { async requestAdapter() {
            calls.push('probe');
            if (adapter instanceof Error) throw adapter;
            return adapter;
        } } },
        importScripts(url) { calls.push('import ' + url); },
        ort: {
            env: { wasm: {}, webgpu: { device: { lost } } },
            InferenceSession: { async create(bytes, options) {
                const backend = options.executionProviders[0];
                assert.equal(bytes, backend + '-model');
                calls.push('load ' + backend);
                if (failOpen && backend === 'webgpu') throw new Error('device unavailable');
                return {
                    async run(feeds) {
                        calls.push('run ' + backend);
                        if (failRun && backend === 'webgpu') throw new Error('driver error');
                        if (failCPU && backend === 'wasm') throw new Error('CPU failed');
                        return feeds;
                    },
                    async release() { calls.push('release ' + backend); },
                };
            } },
        },
    });
    ctx.self = ctx;
    const Model = vm.runInContext(src + '\nBrowserModel', ctx);
    calls.length = 0;
    const load = (preference) => Model.load(backend => backend + '-model', preference, () => calls.push('fallback'));
    return { ctx, calls, load, loseDevice };
}

test('accepts only the editor’s local workers, including manifest names', () => {
    const { ctx, calls } = worker();
    const start = script => ctx.onmessage({ data: { script } });
    assert.throws(() => start('https://elsewhere.test/inference/sam2-worker.js'));
    assert.throws(() => start('../sam2-worker.js'));
    assert.throws(() => start('other.js'));
    start('/inference/inference-worker.123abcdef456.js');
    assert.deepEqual(calls, ['import https://local.test/inference/inference-worker.123abcdef456.js']);
});

test('missing, denied or software adapter uses CPU without loading a GPU graph', async () => {
    for (const adapter of [null, new Error('blocked'), { info: { isFallbackAdapter: true } }]) {
        const { load, calls } = worker({ adapter });
        assert.equal((await load()).backend, 'wasm');
        assert.deepEqual(calls, ['probe', 'load wasm']);
    }
    const { ctx, load, calls } = worker();
    delete ctx.navigator.gpu;
    assert.equal((await load()).backend, 'wasm');
    assert.deepEqual(calls, ['load wasm']);
});

test('forced CPU skips probing, working GPU reuses the adapter for both SAM sessions', async () => {
    const { load, calls } = worker();
    assert.equal((await load('wasm')).backend, 'wasm');
    const encoder = await load();
    await encoder.run({});
    await encoder.release();
    const decoder = await load();
    assert.equal(decoder.backend, 'webgpu');
    assert.deepEqual(calls, ['load wasm', 'probe', 'load webgpu', 'run webgpu', 'release webgpu', 'load webgpu']);
});

test('initialisation failure switches both this model and subsequent sessions to CPU', async () => {
    const { load, calls } = worker({ failOpen: true });
    assert.equal((await load()).backend, 'wasm');
    assert.equal((await load()).backend, 'wasm');
    assert.deepEqual(calls, ['probe', 'load webgpu', 'fallback', 'load wasm', 'load wasm']);
});

test('a failed run retries the same tensors once and keeps CPU for the next preview', async () => {
    const { load, calls } = worker({ failRun: true });
    const model = await load();
    const features = { x: new Float32Array([1, 2]) };
    assert.equal(await model.run(features), features);
    assert.equal(model.backend, 'wasm');
    await model.run(features);
    assert.deepEqual(calls, [
        'probe', 'load webgpu', 'run webgpu', 'fallback', 'release webgpu', 'load wasm', 'run wasm', 'run wasm',
    ]);
});

test('losing a previously working GPU is handled before running another request', async () => {
    const { load, loseDevice, calls } = worker();
    const model = await load();
    await model.run({});
    loseDevice();
    await Promise.resolve();
    await model.run({});
    assert.equal(model.backend, 'wasm');
    assert.equal(calls.filter(s => s === 'run webgpu').length, 1);
});

test('CPU errors are surfaced without looping', async () => {
    const { load, calls } = worker({ failRun: true, failCPU: true });
    const model = await load();
    await assert.rejects(model.run({}), /CPU failed/);
    assert.equal(calls.filter(s => s === 'run wasm').length, 1);
});
