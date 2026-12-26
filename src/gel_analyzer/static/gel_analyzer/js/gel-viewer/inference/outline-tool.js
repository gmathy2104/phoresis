// The proposal stays in this dialog until accepted. Reuse the editor's regular save
// path and keep the original band type, detection source, peak position and notes.
(function (global) {
    'use strict';
    const side = 1024;

    function bounds(points) {
        const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
        return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
    }

    function boxFor(band) {
        if (band.polygon?.length >= 3) return bounds(band.polygon);
        const { bbox_x: x, bbox_y: y, bbox_width: w, bbox_height: h } = band;
        return [x, y, x + w, y + h];
    }

    function pixelsFor(image) {
        const canvas = document.createElement('canvas');
        canvas.width = canvas.height = side;
        const ctx = canvas.getContext('2d');
        ctx.drawImage(image, 0, 0, side, side);
        return ctx.getImageData(0, 0, side, side).data;
    }

    function preview(canvas, image, polygon, width, height) {
        const [x, y, right, bottom] = bounds(polygon);
        const scale = Math.min(680 / (right - x), 252 / (bottom - y));
        const dx = (canvas.width - scale * (x + right)) / 2;
        const dy = (canvas.height - scale * (y + bottom)) / 2;
        const ctx = canvas.getContext('2d');
        ctx.drawImage(image, dx, dy, width * scale, height * scale);
        ctx.beginPath();
        for (const [px, py] of polygon) ctx.lineTo(dx + px * scale, dy + py * scale);
        ctx.closePath();
        ctx.lineWidth = 6;
        ctx.strokeStyle = '#0f172a';
        ctx.stroke();
        ctx.lineWidth = 3;
        ctx.strokeStyle = '#67e8f9';
        ctx.stroke();
        canvas.hidden = false;
    }

    class OutlineTool {
        constructor(app) {
            this.app = app;
            this.dialog = document.getElementById('gv-outline');
            this.status = this.dialog.querySelector('[role=status]');
            this.canvas = this.dialog.querySelector('canvas');
            this.apply = this.dialog.querySelector('[data-apply]');
            this.dialog.querySelector('[data-cancel]').onclick = () => this.close();
            this.dialog.oncancel = (e) => { e.preventDefault(); this.close(); };
            this.apply.onclick = () => this.accept();
        }

        release() {
            clearTimeout(this.idle);
            this.worker?.terminate();
            this.worker = null;
        }

        close() {
            if (this.busy) this.release();
            else this.idle = setTimeout(() => this.release(), 60000);
            this.busy = false;
            this.proposal = null;
            this.dialog.close();
            global.GelViewer.Layers.close(this.dialog);
        }

        fail(message) {
            this.release();
            this.busy = false;
            this.status.textContent = message;
        }

        open(id) {
            const app = this.app;
            const band = app.stateManager.getBand(id);
            if (!app.isEditable || this.dialog.open || !band) return;
            if (band._isSaving || band._isNew || String(id).startsWith('temp_')) {
                app._showMessage('Save this band before refining its outline.');
                return;
            }
            clearTimeout(this.idle);
            this.canvas.hidden = true;
            this.apply.disabled = true;
            this.status.textContent = 'Loading SAM 2.1 on this device (about 159 MB on first use)…';
            const returnTo = document.activeElement;
            this.dialog.showModal();
            global.GelViewer.Layers.open(this.dialog, { modal: true, returnTo, close: () => this.close() });
            const image = app.container.querySelector('.gv-image');
            if (!image?.naturalWidth) return this.fail('Wait for the image to load and try again.');
            const { imageWidth: width, imageHeight: height, sam2: urls } = app.options;
            const original = boxFor(band);
            const box = original.map((v, i) => Math.min(side, Math.max(0, v * side / (i % 2 ? height : width))));
            if (!box.every(Number.isFinite) || box[0] >= box[2] || box[1] >= box[3]) {
                return this.fail('This band needs a valid outline or rectangle.');
            }
            this.busy = true;
            try {
                const pixels = this.worker ? null : pixelsFor(image);
                this.worker ??= global.GelViewer.InferenceUtils.createWorker(urls.worker);
                const worker = this.worker;
                worker.onerror = () => {
                    if (worker === this.worker) this.fail('Could not start SAM 2.1. The original outline is unchanged.');
                };
                worker.onmessage = ({ data }) => {
                    if (worker !== this.worker) return;
                    if (data.status) { this.status.textContent = data.status; return; }
                    if (data.error) return this.fail(data.error);
                    this.busy = false;
                    const detail = global.GelViewer.InferenceUtils.computeLabel(data.backend, data.inferenceMs);
                    const polygon = data.polygon.map(([x, y]) => [Math.round(x * width / side), Math.round(y * height / side)])
                        .filter(([x, y], i, a) => !i || x !== a[i - 1][0] || y !== a[i - 1][1]);
                    const [x, y, right, bottom] = bounds(polygon);
                    if (polygon.length < 3 || !(right > x && bottom > y)) {
                        this.status.textContent = `No outline found in this box. The original band is unchanged. ${detail}`;
                        return;
                    }
                    preview(this.canvas, image, polygon, width, height);
                    this.proposal = { band, id, original, changes: {
                        polygon, bbox_x: x, bbox_y: y, bbox_width: right - x, bbox_height: bottom - y
                    } };
                    this.status.textContent = `The cyan line shows the proposed outline. Apply to save it. ${detail}`;
                    this.apply.disabled = false;
                };
                worker.postMessage({ urls, box, pixels, backend: global.GelViewer.InferenceUtils.backendPreference() }, pixels ? [pixels.buffer] : []);
            } catch {
                this.fail('Cannot prepare the image on this device. The original outline is unchanged.');
            }
        }

        accept() {
            if (!this.proposal) return;
            const { id, band, original, changes } = this.proposal;
            const app = this.app;
            this.close();
            if (!app.isEditable || app.stateManager.getBand(id) !== band || boxFor(band).some((v, i) => v !== original[i])) {
                app._showMessage('The band changed. Preview the outline again.');
                return;
            }
            app._updateBand(id, changes);
            app.renderer.removeBand(id);
            app.renderer.renderBand(band);
            app._selectAnnotation('band', id);
        }
    }

    global.GelViewer.OutlineTool = OutlineTool;
})(window);
