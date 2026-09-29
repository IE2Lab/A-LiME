# Validation record

Environment: macOS Apple Silicon, Python 3.12.14. Exact dependency versions are
recorded in `constraints-macos-py312.txt`. This environment was created locally
in the repository's `.venv`; the historical environment was not changed.

## Software checks

- 42 functional tests pass (`python -m pytest modern/tests -q`).
- Ruff checks pass.
- `pip check` reports no broken requirements.
- A distributable wheel builds and contains the crop-editor HTML and license.
- CLI installation and help work.
- PDF page selection and DPI scaling were tested with a generated two-page PDF.
- Figure 2f was rendered at 600 DPI and all ten prepared crops were visually
  inspected. Selected annotation masks preserve original crops for comparison.

Recognition unit tests use explicit test doubles. They exercise output behavior,
not neural-model accuracy. Real recognition is recorded separately below.

## Browser editor limitation

The editor's file-generation test passes. Interactive browser verification was
not completed because the browser tool's URL policy blocked local-file navigation.
No alternate browser route was used to bypass that policy. The generated editor
is available for a manual check in a normal browser.

## Sample scope

Sample: Ma et al., Nature Communications 16, 8396 (2025),
DOI 10.1038/s41467-025-63303-7, PDF page 5, Figure 2f.
The ten crop boxes, compound labels and annotation cleanup settings were defined
manually. Automatic molecule detection and OCR label association were not evaluated.

The reference SMILES are a separate provisional manual transcription of the
figure, not author-supplied ground truth. The recognizer does not read that
reference. Since crop settings were tuned on this paper, agreement here is a
sample smoke test and must not be interpreted as general recognition accuracy.

## Real DECIMER integration result

The local DECIMER 2.8.0 run completed successfully using TensorFlow 2.20.0,
RDKit 2026.3.6 and pypdfium2 5.13.0. No images were sent to an external service.

- 10/10 molecular regions produced RDKit-valid SMILES.
- 10/10 canonical structures matched the provisional manual transcription.
- All 10 SDF records reopened successfully in RDKit.
- Minimum token scores ranged from 0.633 to 0.971; four were below 0.8 even
  though their predicted structures matched the reference.
- Each result remains marked for human review.
- First model initialization took roughly 2–3 minutes on this machine, after
  downloading both archives. Reuse a recognizer in one Python process for batches.

Source SHA-256: `e3fcb8dff404e74861604249e273e38ed1732f3f331cd82fd7608e4a01e1028b`.

Portable result records: `examples/ma2025-figure2f-results.csv` and
`examples/ma2025-figure2f-evaluation.json`. Crop paths in the CSV are relative
to the generated output directory; crops/PDF/model weights are not bundled here.
The local full output is at `../output/ma2025/results/`, including `review.html`,
`comparison.png`, CSV, JSON, SDF and original/prepared crops.

## Automatic detection and recognition on the complete Kumar figure

Tested September 24, 2026 on the supplied 1486 × 1222 screenshot of a multi-panel
figure from Kumar et al. (2025), Electrolytomics. This run used the **complete
figure image**, not a PDF page. Source SHA-256:
`cfcd3c47c17e57e3836d8752c75f8017244af8356802be96eed95abce7c44e14`.

`--mode auto` now uses MolDetv2's general 640-pixel ONNX model through ONNX Runtime
1.30.0, with 768-pixel overlapping source tiles, score threshold 0.5 and global
NMS IoU 0.45. The integrated whole-image and tiled detector runs reproduced all
boxes from the approved detector-only comparison (22 and 23 boxes, respectively).
The final recognition run used tiling and zero additional source crop margin.
DECIMER receives each crop with 16 pixels of white padding; source colors remain.
No manually selected boxes, annotation masks, labels, or reference SMILES were
passed to inference. Model SHA-256:
`17a4b980fdaa8106838a268217efd7320d2b8db35dd7a043c5d4a51d656b5f19`.

| Measure | Result |
| --- | --- |
| Detections | 23: all 22 fully visible depictions plus one partly obscured depiction |
| Manual reference box matches, one-to-one IoU >= 0.5 | 23/23; no unmatched predictions |
| RDKit-valid predictions | 23/23 |
| Exact canonical SMILES matches to scorable provisional references | 17/21 |
| Excluded from chemical correctness scoring | 2 |
| SDF records successfully reopened | 23/23 |

The reference in `examples/kumar-figure-reference.json` is a provisional manual
transcription prepared before examining the initial recognition output. It is not
author-verified ground truth. Repeated depictions count separately. The excluded
cases are `molecule-020` (FDMB is physically hidden by a tooltip) and `molecule-012`
(the Si diagram draws three bonds without explicitly specifying H or a radical).
The latter prediction contains a silicon radical and is flagged for review.
The occluded input still produces valid SMILES; those SMILES cannot establish the
identity of the hidden original molecule.

The four scored mismatches remain in the output, without hand-correction:

| Output ID | Observed error |
| --- | --- |
| molecule-005 | Included `8.75 V` annotation yields an extra zinc/oxygen fragment |
| molecule-007 | Perfluorooctane is recognized as a seven-carbon chain |
| molecule-013 | Included `0.999` annotation yields spurious Sb/O chemistry |
| molecule-016 | Numerical annotation fragments yield an extra ethane fragment |

All four have minimum recognition token scores below 0.8, but several correct
predictions also have low scores. Confidence alone cannot determine correctness.
All 23 retain `needs_review: true`. No automatic numeric-label removal or recovery
of occluded atoms is implemented. Detection is working on this figure; recognition
still needs review for small structures and neighboring numerical annotations.

A preliminary run with two additional source pixels around detections yielded
22/23 valid predictions and 15/21 exact matches. Visual inspection showed that
expansion admitted more annotation fragments. The default therefore preserves the
tested detector's original boxes (`--crop-margin 0`); padding is configurable for
other inputs. This choice was checked on this same figure, so these figures are
development diagnostics, not held-out estimates of general accuracy.

Final full artifacts: `../output/moldet-smiles-final/`, including `review.html`,
`regions.png`, source crops, predicted drawings, `results.csv`, `results.json`,
`structures.sdf`, four comparison contact sheets and `evaluation.json`.
The preliminary expanded-crop run is retained at `../output/moldet-smiles/`.
Portable result CSV and evaluation JSON are copied into `examples/`.

Reproduce with the existing model caches (choose a new output directory):

```bash
export PYSTOW_HOME="$PWD/.cache/models"
export CSR2_MODEL_CACHE="$PWD/.cache/moldetv2"
.venv/bin/csr2 '/path/to/complete-figure.png' --mode auto --output output/figure-run
.venv/bin/python modern/scripts/evaluate_detection.py \
  output/figure-run/results.json modern/examples/kumar-figure-reference.json
```

The evaluator verifies the source hash and matches detections to reference boxes
only after inference. It does not alter crops or predictions.
