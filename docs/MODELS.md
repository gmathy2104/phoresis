# Models, downloads and hardware

[Home](../README.md) · [Architecture](ARCHITECTURE.md) · [Mac server](INSTALL-MAC.md) · [Windows server](INSTALL.md)

## A Mac mini and several browsers

Open the same Phoresis address from each PC or Mac. The Mac mini stores the files, serves
the application and checks each save. Each browser runs the editor’s neural models locally
in a Web Worker using [ONNX Runtime Web](../src/gel_analyzer/static/gel_analyzer/js/vendor/onnxruntime/README.md).
**No RTX card is required.** A GPU attached to the server does not accelerate the browser
on another computer.

```mermaid
flowchart LR
  subgraph Server["Mac mini or Windows host"]
    Caddy --> Django
    Django --> DB[(PostgreSQL)]
    Django --> Media[(Image storage)]
    Caddy --> Assets[Local static files]
  end
  subgraph Client["PC or Mac"]
    Editor --> Worker[ONNX Runtime Web]
    Worker --> Preview
  end
  Editor -->|HTTPS session, open image and save edits| Caddy
  Assets -->|JS, WASM and requested ONNX files| Worker
  Preview -->|Review| Editor
```

| Editor action | Requested model files under `gel_analyzer/ml/` | Execution on the client |
|---|---|---|
| Detect lanes | `gel_analysis_webgpu.onnx` or `gel_analysis.onnx` (45 MB each) | WebGPU or CPU |
| Detect bands | `bands_2026-10-23.onnx` (56 MB) | WebGPU or CPU |
| Refine a saved band’s outline | `sam2/sam2.1_t_encoder.onnx` (134 MB) and `sam2/sam2.1_t_decoder.onnx` (25 MB) | WebGPU or CPU |

Sizes are rounded uncompressed file sizes. The shared runtime also has a WASM binary
of about 25 MB. Opening a page does not install software on the workstation. Each browser
profile may cache responses, revalidate them or download them again. A new model version,
private browsing or clearing the cache can cause another transfer. The browser can reach a
local server without internet access after installation. Keep the connection to Phoresis
for sign-in, opening images, validation and saving.

The server supplies the band model URL, settings and expected SHA-256 through the
[band model API](../src/gel_analyzer/views/band_model_api.py). It checks the configured
file and receives proposed boxes for preview and saving. The worker also verifies the
download when Web Crypto is available. The classical detection tools and queued work
still use server code. These are separate from the three browser models.

## Which processor ran the model?

Read the device and elapsed time below the lane count, in the band preview total
or next to the SAM outline instructions. The time covers the model run, including
any retry. Initial downloads and session setup can add time. The first outline
includes image encoding. Subsequent boxes reuse the image features.

- **WebGPU** means the worker selected the browser's GPU execution provider.
  ONNX Runtime can still run individual operations on the CPU.
- **CPU** means WebAssembly. A browser without an available hardware adapter can
  use all three tools. Check HTTPS, browser support and graphics acceleration
  on the computer running the browser if this was unexpected.
- **WebGPU + CPU** can appear if the SAM encoder ran on the GPU and the decoder
  switched to the CPU. The next box reports just the decoder.

Each [worker session](../src/gel_analyzer/static/gel_analyzer/js/gel-viewer/inference/onnx-session.js)
tries the browser's high-performance adapter when available. The browser chooses
the device. A failed GPU setup or run triggers one CPU attempt and keeps that
worker on CPU. The lane worker downloads the original CPU graph if it switches.
The band and SAM workers reuse their downloaded bytes. Reload the page to retry
the GPU. To compare against CPU, set the site storage key `gelViewer.inferenceBackend`
to `wasm` in browser developer tools and reload. Remove it and reload for automatic
selection. The existing `gelViewer.bandModelBackend` key only affects bands.

## Review a proposed outline

1. Open a saved, editable analysis. Right-click a saved band or select it and press Shift+F10.
2. Choose **Refine outline with SAM 2.1**. The first request loads both models and prepares the displayed image.
3. Review the proposed outline in cyan. **Cancel** or Escape leaves the previous geometry intact.
   **Apply outline** submits the polygon through the ordinary band edit endpoint. Check the save message.

The editor keeps the original detection source, peak position and other annotations.
The outline is a proposal and may be inaccurate. The worker keeps features for this image
to handle another request. It releases the encoder after use and ends after a minute of
inactivity following a review. Closing a running preview stops the worker. No separate image
embedding request or inference service is needed. Old saved polygons and their source labels
remain readable. See [the editor guide](../src/gel_analyzer/static/gel_analyzer/js/gel-viewer/README.md).

## Integration changes for SAM 2

Phoresis 1.6.0 removed two editor routes when it replaced MobileSAM with SAM 2.1.
Existing installations using only the Phoresis interface need no data conversion.

| Route removed in 1.6.0 | What to change when upgrading |
|---|---|
| `GET` or `POST /api/analyses/<uuid>/sam-embeddings/` | Remove the request. The browser now prepares image features locally. There is no replacement server endpoint for embeddings. |
| `PUT /api/bands/bulk-update-polygons/` | Save each accepted outline with the existing [band edit handler](../src/gel_analyzer/views/api.py) at `PUT /api/bands/<uuid>/`. See the [current routes](../src/gel_analyzer/urls.py). |

These edits still use a signed-in session, CSRF protection and the usual edit permissions.
See [the full 1.6.0 overview](releases/1.6.0.md) for the corresponding interface changes.

## Verify and troubleshoot

| Observation | Check |
|---|---|
| First run takes longer | In browser developer tools open Network and filter by `onnx` or `wasm`. Check the Phoresis origin, transfer size and any failed requests. |
| CPU shown after a GPU run | Check the browser console for a device loss or failed WebGPU operation. Reload to try the GPU again. |
| A model URL returns HTML, a few bytes or a 404 | Check sign-in, then check LFS files and collected static assets on the server. An HTML sign-in response cannot be loaded as a model. |
| Preview runs out of memory | Close other large tabs, reload and retry. The in-memory tensors need space beyond the download size. Leave the original outline if preview fails. |
| Old page after an update | Reload the editor. Verify that templates, static manifest and models come from the same build. Check the server logs if a save fails. |

On the **server checkout**, run `git lfs ls-files -s`. Expect five ONNX files and the
runtime WASM at megabyte sizes. On a new clone use `git lfs install --local` followed
by `git lfs pull`. A Git LFS pointer is a small text file. The Mac and Windows installers
check the six assets. Run the normal deployment procedure after recovering files.
For a prebuilt Windows CPU image, also verify the image being served. The container
gets its files from that image, independently of the files in the host clone.

## Lane model export

Both graphs use the same trained weights. The CPU path keeps the original file.
On the test Mac, running that original graph directly on WebGPU was slower and
missed columns in a synthetic grid. The GPU export uses ONNX opset 19 and
float32 arithmetic with compact float16 weights. The export validates the
source SHA-256 and checks the converted graph. To reproduce it from the repo root
with Git LFS files present, use a development checkout.

```sh
ml=src/gel_analyzer/static/gel_analyzer/ml
uv run --no-project --python 3.12 --with onnx==1.24.0 python scripts/export_lanes.py \
  "$ml/gel_analysis.onnx" "$ml/gel_analysis_webgpu.onnx"
```

On five synthetic grids in Chrome on an Apple M5 Pro, the GPU export and the
original CPU graph agreed on the class of all 40 detections. Eight bounding boxes
differed by up to two pixels at 640 × 640. Results can vary with hardware and
thresholds. Review the overlay before accepting. These tests establish browser
compatibility only. See [browser checks](DESIGN.md#11-browser-checks).

## SAM 2.1 provenance and export

The [image model](https://github.com/facebookresearch/sam2) is Meta’s SAM 2.1 Hiera Tiny.
It accepts a box on a still image. We picked the smallest 2.1 checkpoint to limit transfers.
[SAM 3](https://github.com/facebookresearch/sam3) also supports visual prompts. Its additional
concept search features are outside this editor action. This choice makes no claim about
relative accuracy on lab images.

- [Official checkpoint and SHA-256](https://huggingface.co/facebook/sam2.1-hiera-tiny/blob/main/sam2.1_hiera_tiny.pt) · [pinned Meta source](https://github.com/facebookresearch/sam2/tree/2b90b9f5ceec907a1c18123530e92e794ad901a4)
- [Export script](../scripts/export_sam2.py) · [model notice](../src/gel_analyzer/static/gel_analyzer/ml/sam2/NOTICE.txt) · [Apache 2.0 license](../src/gel_analyzer/static/gel_analyzer/ml/sam2/LICENSE.txt)
- [Browser worker](../src/gel_analyzer/static/gel_analyzer/js/gel-viewer/inference/sam2-worker.js) · [review and save](../src/gel_analyzer/static/gel_analyzer/js/gel-viewer/inference/outline-tool.js)

Only maintainers replacing the models need this optional export. Use a disposable
environment outside the service. Run from a development checkout on Apple Silicon with
Python 3.12. The script checks the checkpoint digest before loading it. Keep the source
checkpoint outside the repository.

```sh
work=$(mktemp -d)
git clone https://github.com/facebookresearch/sam2.git "$work/meta"
git -C "$work/meta" checkout 2b90b9f5ceec907a1c18123530e92e794ad901a4
curl -fL https://dl.fbaipublicfiles.com/segment_anything_2/092824/sam2.1_hiera_tiny.pt \
  -o "$work/sam2.1_hiera_tiny.pt"
uv venv --python 3.12 "$work/env"
uv pip install --python "$work/env/bin/python" torch==2.11.0 torchvision==0.26.0 \
  tqdm hydra-core==1.3.8 iopath==0.1.10 onnx==1.24.0 onnxruntime==1.32.0 onnxsim==0.9.0
PYTHONPATH="$work/meta" "$work/env/bin/python" scripts/export_sam2.py \
  "$work/sam2.1_hiera_tiny.pt" "$work/out"
```

The export checks a synthetic rectangle against Meta’s predictor. The encoder uses
a square 1024-pixel input. The decoder takes three feature maps and two box corners.
Keep both files from the same export. After placing them in `ml/sam2/`, run the
[browser tests](DESIGN.md#11-browser-checks) with Git LFS files present. Check the
staged files with `git lfs ls-files -s`. Desktop ONNX validation alone can miss browser
shape errors. Test representative images separately before relying on any new model.
