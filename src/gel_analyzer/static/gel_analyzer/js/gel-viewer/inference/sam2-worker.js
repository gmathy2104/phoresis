// Meta SAM 2.1 Hiera Tiny. See scripts/export_sam2.py for the fixed 1024 × 1024 contract.
// One worker belongs to a single image. Only the decoder and features survive the first box.
const size = 1024;
let features, decoder;

async function session(url, backend) {
    const response = await fetch(url);
    if (!response.ok) throw new Error('Model unavailable. Check the connection and the server’s Git LFS files.');
    const bytes = await response.arrayBuffer();
    if (bytes.byteLength < 1024 * 1024) throw new Error('Incomplete model. Check Git LFS on the server.');
    return BrowserModel.load(() => bytes, backend, () => {
        self.postMessage({ status: 'Retrying on CPU…' });
    });
}

async function encode(urls, pixels, backend) {
    const mean = [0.485, 0.456, 0.406];
    const std = [0.229, 0.224, 0.225];
    const area = size * size;
    const rgb = new Float32Array(area * 3);
    for (let c = 0; c < 3; c++) {
        for (let i = 0; i < area; i++) {
            rgb[c * area + i] = (pixels[4 * i + c] / 255 - mean[c]) / std[c];
        }
    }
    const encoder = await session(urls.encoder, backend);
    try {
        self.postMessage({ status: `Preparing this image on ${encoder.backend === 'webgpu' ? 'WebGPU' : 'CPU'}…` });
        const start = performance.now();
        features = await encoder.run({ image: new ort.Tensor('float32', rgb, [1, 3, size, size]) });
        return { backend: encoder.backend, elapsed: performance.now() - start };
    } finally {
        await encoder.release();
    }
}

// Trace the outside of the connected mask that meets the prompt nearest its centre.
// Edges run clockwise around foreground pixels. At a diagonal contact, turn right first
// so the path cannot jump to a different component. Only store points where it turns.
function outline(mask, [left, top, right, bottom]) {
    const cx = (left + right) / 2, cy = (top + bottom) / 2;
    const inside = (x, y) => x >= 0 && y >= 0 && x < size && y < size && mask[y * size + x] > 0;
    let x, y, best = Infinity;
    for (let j = Math.floor(top); j < bottom; j++) {
        for (let i = Math.floor(left); i < right; i++) {
            if (!inside(i, j)) continue;
            const distance = (i - cx) ** 2 + (j - cy) ** 2;
            if (distance < best) { best = distance; x = i; y = j; }
        }
    }
    if (best === Infinity) return [];
    // Reach an external edge even if the mask contains holes by following the component
    // to its topmost occupied row.
    const queue = new Uint32Array(mask.length);
    queue[0] = y * size + x;
    let count = 1;
    const seen = new Uint8Array(mask.length);
    seen[queue[0]] = 1;
    const dx = [1, 0, -1, 0], dy = [0, 1, 0, -1];
    for (let i = 0; i < count; i++) {
        const col = queue[i] % size, row = Math.floor(queue[i] / size);
        if (row < y) { x = col; y = row; }
        for (let k = 0; k < 4; k++) {
            const a = col + dx[k], b = row + dy[k], index = b * size + a;
            if (inside(a, b) && !seen[index]) { seen[index] = 1; queue[count++] = index; }
        }
    }
    while (inside(x - 1, y)) x--;
    const x0 = x, y0 = y;
    const poly = [[x, y]];
    let d = 0;
    for (let steps = 0; steps < 4 * count; steps++) {
        x += dx[d]; y += dy[d];
        if (x === x0 && y === y0) return poly;
        // Pixels immediately to the right and left of the next straight segment.
        const rx = x + (dx[d] - dy[d] - 1) / 2, ry = y + (dy[d] + dx[d] - 1) / 2;
        if (!inside(rx, ry)) {
            d = (d + 1) % 4;
        } else if (inside(rx + dy[d], ry - dx[d])) {
            d = (d + 3) % 4;
        } else continue;
        poly.push([x, y]);
    }
    return [];
}

self.onmessage = async ({ data: { urls, pixels, box, backend } }) => {
    try {
        let encoded;
        if (!decoder) {
            encoded = await encode(urls, pixels, backend);
            decoder = await session(urls.decoder, encoded.backend);
        }
        self.postMessage({ status: 'Finding the outline…' });
        const prompt = new ort.Tensor('float32', Float32Array.from(box), [1, 2, 2]);
        const start = performance.now();
        const { masks } = await decoder.run({ ...features, box: prompt });
        const inferenceMs = (encoded?.elapsed || 0) + performance.now() - start;
        self.postMessage({
            polygon: outline(masks.data, box),
            backend: encoded && encoded.backend !== decoder.backend ? 'mixed' : decoder.backend,
            inferenceMs,
        });
    } catch (error) {
        console.error('SAM 2.1', error);
        self.postMessage({ error: 'SAM 2.1 could not run. Check the model files and available memory. No change was made.' });
    }
};
