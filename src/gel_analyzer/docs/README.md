# `gel_analyzer`

Gel electrophoresis image analysis — the scientific core of Phoresis.

## Purpose

End-to-end pipeline for SDS-PAGE / Dot Blot / Western Blot images:
- Upload + thumbnail + display-image generation.
- Lane and band annotation in the SVG editor, with optional SAM 2.1 outline review.
- MW calibration (single + multi-ladder, Hungarian + RANSAC matching).
- Hybrid band detection (CV2 + d1/d2 derivative + cross-lane consensus).
- Densitometry (Gaussian fitting, peak deconvolution, normalization, POI purity).
- Lane comparison (electropherograms + 4-panel cross-lane view).
- Report generation (Word, Excel, PowerPoint).

## Data models

| Model | Purpose | Notes |
|---|---|---|
| `GelAssay` | meaning and readout of an image | [model](../models/gel_assay.py) |
| `GelImage` | uploaded gel + thumbnail + display | uploaded_by FK to accounts.User |
| `GelAnalysis` | analysis session | created_by, approved_by FKs |
| `Lane` | rectangle / quad / polygon lane | sample_metadata JSONField (no central sample registry — Phoresis is single-purpose) |
| `Band` | individual band | created_by FK; metadata JSONField for hybrid_phase etc. |
| `MWMarker` | MW value at a Y position | linked to LADDER lanes |
| `LadderTemplate` | reusable MW ladder | global templates seeded by `seed_ladder_templates` |
| `LadderBandDefinition` | individual band in a ladder | mw_kda + band_order |
| `LadderCalibration` | per-lane calibration result | log-linear / polynomial fit coefficients |
| `MultiLadderCalibrationConfig` | analysis-level multi-ladder config | gel-smile correction support |
| `DensitometryResult` | per-band Gaussian fit + integration | one-to-one with Band |
| `LaneDensitometrySummary` | per-lane aggregates + POI purity | one-to-one with Lane |
| `DensitometryJob` | async densitometry tracking | RUNNING/FAILED state machine |
| `SavedComparison` | persisted lane comparison | view_settings JSONField |
| `SavedComparisonLane` | M2M through with order | preserves comparison panel order |

## Quantification

`ProteinQuantCalibration` (one active per analysis) + `ProteinQuantCalibrationPoint`
mirror the `LadderCalibration` / `MWMarker` pattern. CALIBRATION lanes carry one
CALIBRATION-typed band whose `quant_point` declares the loaded amount. CONTROL
lanes use the same band/point pair but the `role` field is set to CONTROL — they
are projected onto the curve for QC, never fitted.

`Lane.protein_load_ug` and `Lane.protein_load_type` are kept as-is for sample
loading-condition traceability; they no longer feed the calibration. Use
`Band.quant_point.load_amount` for calibration math.

## Services

```
services/
├── band_detection/        # CV2 + derivative + hybrid + cross-lane
│   └── BandDetectionService — primary entry point
├── calibration/           # single + multi-ladder calibration
│   └── LadderCalibrationService, MultiLadderCalibrationService
├── densitometry/          # Gaussian fitting + deconvolution + normalizer
│   └── DensitometryService — primary entry point
├── band_model.py          # configuration and integrity checks for the browser band model
├── lane_geometry/         # lane outline and coordinate helpers
├── quantification/        # calibration and history
├── readouts.py            # analysis readouts
├── studio/                # template-learning UI for the admin
├── report/                # Word / Excel / PowerPoint exports
├── file_handler.py        # upload pipeline (cv2 / tifffile / Pillow)
├── scn_parser.py          # Bio-Rad .scn format
└── template_learning.py   # learn ladder pattern from training calibrations
```

All services log via `phoresis_core.logging_config.get_logger(__name__)`.

## Computation and APIs

The editor [loads three ONNX models](../../../docs/MODELS.md) on the user's computer.
The lane model, the band model and optional SAM 2.1 contour preview each run in a
dedicated browser worker. The server persists ordinary edits and validates proposals.
Historical `SAM` source values remain valid for existing records.

[Server tasks](../tasks.py) include classical lane and bulk detection, CV2 bulk
detection, densitometry, CSV export and two worker probes. The main tasks use
`robust_task`. The ping tasks use `shared_task`.

| Where | Purpose |
|---|---|
| `/images/` and `/analyses/` | Image and analysis lists |
| `/analyses/<uuid>/annotate/` | [Editor](../static/gel_analyzer/js/gel-viewer/README.md) |
| `/analyses/<uuid>/densitometry/` | Densitometry workbench |
| `/explore/` and `/comparisons/compare/` | Exploration and comparison |
| `/api/analyses/<uuid>/band-model/` | Model context with `preview/` and `save/` subroutes |
| `/api/bands/<uuid>/` | Per-band edits including an accepted outline |
| `/api/tasks/<task_id>/status/` | Background job status |
| `/api/v1/` | Versioned REST endpoints and quantification routes |

Consult [application URLs](../urls.py) and the [REST router](../api/urls.py).
The API uses the browser session. Keep file operations on the configured storage.

## Integration notes

- `Lane.sample_metadata` is the extension point for analyzer-specific data — never break the existing schema; add fields here.
- `signals.py` is intentionally empty — see its docstring for how to reintroduce hooks if a future app adds a sample registry.
