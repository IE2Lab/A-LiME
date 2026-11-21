# Electrolyte property extraction plan

Expand the data extraction capabilities of the A-LiME pipeline to identify, extract, digitize, and merge data/properties related to:

- Ionic conductivity of the electrolyte and electrolyte solvents/salts
- Viscosity of the electrolyte and electrolyte solvents/salts
- Density of the electrolyte and electrolyte solvents/salts

This will be achieved by:

1. Updating `CaptionMiner`'s prompt in [prompt.py](https://github.com/IE2Lab/A-LiME/blob/main/libs/caption/prompt.py) to target figures presenting these properties.
2. Updating `All_ExperimentalMiner`'s sub-categorization and extraction prompts in [prompt.py](https://github.com/IE2Lab/A-LiME/blob/main/libs/experimental/prompt.py) to parse these parameters into the `electrolyte` metadata structure.

## User Review Required

> **Important**
>
> This update adds new fields to the `electrolyte` nested dictionary in the final output JSON schema:
>
> - `"ionic_conductivity"`: `{"value": float, "unit": str, "temperature": {"value": float, "unit": str}}`
> - `"viscosity"`: `{"value": float, "unit": str, "temperature": {"value": float, "unit": str}}`
> - `"density"`: `{"value": float, "unit": str, "temperature": {"value": float, "unit": str}}`
> 
> Any downstream consumers of the JSON output should be aware that these optional fields may now be populated.

## Open Questions

None. The expansion fits cleanly into A-LiME's modular schema-matching structure.

## Proposed Changes

### Caption Extraction

#### [MODIFY] [prompt.py](https://github.com/IE2Lab/A-LiME/blob/main/libs/caption/prompt.py)
- Expand `PROMPT_CAPTION` to instruct the model to select figures that show ionic conductivity, viscosity, or density of electrolytes and their components (in addition to cycling performance).

### Experimental Parameter Extraction

#### [MODIFY] [prompt.py](https://github.com/IE2Lab/A-LiME/blob/main/libs/experimental/prompt.py)
- Update `PROMPT_SUB_CATEGORIZE` instructions so that paragraphs discussing ionic conductivity, viscosity, and density of the electrolyte/solvents are correctly categorized as `electrolyte`.
- Update `PROMPT_ELECTROLYTE` and `PROMPT_ELECTROLYTE_NOT_MENTIONED` schemas to define and extract the fields: `ionic_conductivity`, `viscosity`, and `density`, including their units and temperature of measurement.

## Verification Plan

### Automated Tests
- Run `python download_and_extract.py` with a DOI that discusses these electrolyte properties to verify that caption mining, sub-categorization, data extraction, and merging succeed, producing the correct JSON schema.
- We will construct a custom test paragraph in a scratch script in `test_electrolyte_extraction.py` to evaluate the LLM prompts directly.
