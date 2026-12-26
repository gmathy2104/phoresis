// Run with Node. Test component selection and edge tracing without a browser or model download.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const worker = { location: { href: 'http://localhost/static/inference/sam2-worker.js' } };
const context = { self: worker, URL, importScripts() {}, ort: { env: { wasm: {} } } };
vm.runInNewContext(fs.readFileSync(require.resolve('../inference/sam2-worker.js'), 'utf8'), context);

const mask = new Float32Array(1024 * 1024);
function rect(x, y, width, height, value = 1) {
    for (let j = y; j < y + height; j++) mask.fill(value, j * 1024 + x, j * 1024 + x + width);
}
function trace(box) {
    return Array.from(context.outline(mask, box), p => Array.from(p));
}
const box = [0, 0, 100, 100];
assert.deepEqual(trace(box), []);
rect(30, 20, 40, 60);
rect(70, 80, 5, 5); // diagonal contact
rect(45, 45, 10, 10, 0); // hole including the prompt centre
assert.deepEqual(trace(box), [[30, 20], [70, 20], [70, 80], [30, 80]]);
assert.deepEqual(trace([70, 80, 75, 85]), [[70, 80], [75, 80], [75, 85], [70, 85]]);
rect(1014, 1014, 10, 10);
assert.deepEqual(trace([1014, 1014, 1024, 1024]), [[1014, 1014], [1024, 1014], [1024, 1024], [1014, 1024]]);
rect(0, 0, 5, 10);
rect(5, 5, 5, 5);
assert.deepEqual(trace([0, 0, 10, 10]), [[0, 0], [5, 0], [5, 5], [10, 5], [10, 10], [0, 10]]);
