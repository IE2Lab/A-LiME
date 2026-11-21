# Enhance VLM Graph Extraction

> **Superseded (Aug 2026):** the figure-level `metadata` block described here was replaced by the per-series schema (`schema_version` 5) documented in the README "Output Format" section — each series now carries its own electrolyte and conditions.

This plan addresses the missing information in the VLM digitization output by updating the Vision-Language Model prompt and utilizing the existing `Get_smiles` utility to look up chemical SMILES strings.

## User Review Required
No breaking changes. The final output JSON from `digitize_figure_vlm` will contain a new top-level `metadata` dictionary with `cycling_conditions` and `electrolyte_details`.

## Proposed Changes

### 1. `libs/figure/vlm_digitizer.py`
#### [MODIFY] [`vlm_digitizer.py`](https://github.com/IE2Lab/A-LiME/blob/main/libs/figure/vlm_digitizer.py)
- Update `_EXTRACTION_PROMPT` to instruct the VLM to extract:
  - **Cycling Conditions**: C-rate, voltage range, temperature.
  - **Electrolyte Details**: Solvents (names, amounts), Salts (names, concentrations), Additives (names, amounts).
- In the `digitize_figure_vlm` function:
  - Check for the extracted `metadata` in the parsed VLM output.
  - Import `Get_smiles` from `SMILES.get_smiles`.
  - Gather all chemical names (solvents, salts, additives).
  - Use `Get_smiles` to fetch SMILES strings and inject them back into the `electrolyte_details` JSON objects.
  - Add `metadata` to the final returned result.

### 2. `SMILES/get_smiles.py`
#### [MODIFY] [`get_smiles.py`](https://github.com/IE2Lab/A-LiME/blob/main/SMILES/get_smiles.py)
- Currently, `get_exception_smiles_dict()` uses a hardcoded relative path `open('SMILES/smiles_dict.json')`, which will fail if the script is run from another directory (or if imported into `vlm_digitizer.py` and run from elsewhere).
- Update the path resolution to use `os.path.dirname(__file__)` to ensure it can always locate `smiles_dict.json` regardless of the current working directory.

## Verification Plan
- Create a test script or run `download_and_extract.py` with `DIGITIZATION_METHOD = "vlm"` to ensure the final `extracted_data.json` successfully includes the new metadata fields, and that the SMILES are successfully appended for the chemicals found.
