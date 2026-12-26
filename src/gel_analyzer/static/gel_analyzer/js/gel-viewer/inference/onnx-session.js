// Entry point for each editor worker. The page supplies manifest URLs for this
// script and the task. ORT's JS and WASM are vendored together at a fixed path.
const ortBase = new URL('../../vendor/onnxruntime/', self.location.href).href;
importScripts(ortBase + 'ort.min.js');
ort.env.wasm.wasmPaths = ortBase;
ort.env.wasm.numThreads = 1;

let gpuReady;
let gpuFailed = false;
let watchedDevice;

async function selectGPU() {
    try {
        const adapter = await self.navigator.gpu?.requestAdapter({ powerPreference: 'high-performance' });
        if (!adapter || adapter.info?.isFallbackAdapter || adapter.isFallbackAdapter) return false;
        // Use the adapter we actually checked, including on dual-GPU laptops.
        ort.env.webgpu.adapter = adapter;
        return true;
    } catch {
        return false;
    }
}

function watchDevice() {
    const device = ort.env.webgpu.device;
    if (!device || device === watchedDevice) return;
    watchedDevice = device;
    device.lost.then(() => { gpuFailed = true; });
}

// Inputs and outputs are ordinary CPU tensors, including SAM's reusable image
// features. A failed GPU run can be replayed once without another UI action.
class BrowserModel {
    static async load(source, preference, onFallback) {
        const model = new BrowserModel();
        model.source = source;
        model.onFallback = onFallback;
        model.backend = 'wasm';
        if (preference !== 'wasm' && !gpuFailed && await (gpuReady ??= selectGPU())) {
            model.backend = 'webgpu';
            try {
                await model.open();
                watchDevice();
                return model;
            } catch (error) {
                await model.fallback(error);
                return model;
            }
        }
        await model.open();
        return model;
    }

    async open() {
        const bytes = await this.source(this.backend);
        this.session = await ort.InferenceSession.create(bytes, {
            executionProviders: [this.backend],
            graphOptimizationLevel: 'all',
        });
        if (this.backend === 'wasm') this.source = null;
    }

    async fallback(error) {
        console.warn('WebGPU unavailable. Retrying on CPU.', error);
        gpuFailed = true;
        this.backend = 'wasm';
        this.onFallback?.();
        await this.release();
        await this.open();
    }

    async release() {
        try {
            await this.session?.release();
        } catch (error) {
            // A lost device can also reject cleanup. Keep the CPU path usable.
            console.warn('Could not release ONNX session', error);
        }
        this.session = null;
    }

    async run(feeds) {
        if (this.backend === 'webgpu') {
            try {
                if (gpuFailed) throw new Error('GPU device lost');
                const result = await this.session.run(feeds);
                if (gpuFailed) throw new Error('GPU device lost during inference');
                return result;
            } catch (error) {
                await this.fallback(error);
            }
        }
        return this.session.run(feeds);
    }
}

// importScripts installs the task's onmessage before the next queued message.
self.onmessage = ({ data: { script } }) => {
    const url = new URL(script, self.location.href);
    if (new URL('.', url).href !== new URL('.', self.location.href).href ||
        !/^(?:inference|band-model|sam2)-worker(?:\.[a-f0-9]+)?\.js$/.test(url.pathname.split('/').pop())) {
        throw new Error('Unknown inference worker');
    }
    importScripts(url.href);
};
