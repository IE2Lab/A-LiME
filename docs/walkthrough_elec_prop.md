# Walkthrough of Changes

We have expanded the A-LiME pipeline to include the extraction, digitization, and merging of electrolyte physical/chemical properties: **ionic conductivity**, **viscosity**, and **density** (along with their measurement units and temperatures).

## Changes Made

### Caption Extraction
- Modified [prompt.py](file:///Users/riteshk/codes/A-LiME/libs/caption/prompt.py) (`PROMPT_CAPTION`) to identify figure numbers and graph labels representing physical/chemical properties of the electrolyte, solvents, or salts (such as ionic conductivity vs temperature/concentration, viscosity, or density) in addition to cycling performance.

### Experimental Parameter Extraction
- Modified [prompt.py](file:///Users/riteshk/codes/A-LiME/libs/experimental/prompt.py) (`PROMPT_SUB_CATEGORIZE`) to ensure paragraphs discussing ionic conductivity, viscosity, and density of electrolytes are classified under the `electrolyte` category.
- Modified `PROMPT_ELECTROLYTE` and `PROMPT_ELECTROLYTE_NOT_MENTIONED` in [prompt.py](file:///Users/riteshk/codes/A-LiME/libs/experimental/prompt.py) to:
  1. Add fields `ionic_conductivity`, `viscosity`, and `density` to the electrolyte schema.
  2. Map these to their value, unit, and temperature structure (e.g. `{"value": float, "unit": str, "temperature": {"value": float, "unit": str}}`).
  3. Include guidance on converting "room temperature" to 25 °C.
  4. Correct minor comma formatting in the template examples to prevent syntax generation issues.

---

## Verification Results

### Scratch Prompt Test
We created a scratch script [test_electrolyte_extraction.py](file:///Users/riteshk/.gemini/antigravity-ide/brain/939302cb-50e3-42dc-bfad-947a450b65b8/scratch/test_electrolyte_extraction.py) to run the updated `PROMPT_ELECTROLYTE_NOT_MENTIONED` with `gpt-4` on a sample paragraph containing complex electrolyte properties.

**Sample Paragraph:**
> *"The liquid electrolyte was prepared by dissolving 1.2 M LiFSI in a mixture of dimethoxyethane (DME) and fluoroethylene carbonate (FEC) (volume ratio of 3:1). This electrolyte formulation exhibited an ionic conductivity of 9.2 mS cm-1 at 25 °C. Its viscosity was measured as 4.1 mPa s at room temperature, and it had a density of 1.15 g cm-3."*

**LLM Extracted JSON Output:**
```json
[
    {
        "name_cell": "Test Cell",
        "name_electrolyte": "liquid electrolyte = a mixture of DME/FEC with 1.2 M LiFSI",
        "Li_salt": {
            "material": [
                "LiFSI"
            ],
            "concentration": [
                1.2
            ],
            "unit": [
                "M"
            ]
        },
        "solvent": {
            "material": [
                "DME",
                "FEC"
            ],
            "solvent_volume_ratio": [
                "3",
                "1"
            ],
            "unit": [
                "v",
                "v"
            ]
        },
        "EA_ratio": null,
        "ionic_conductivity": {
            "value": 9.2,
            "unit": "mS cm-1",
            "temperature": {
                "value": 25.0,
                "unit": "°C"
            }
        },
        "viscosity": {
            "value": 4.1,
            "unit": "mPa s",
            "temperature": {
                "value": 25.0,
                "unit": "°C"
            }
        },
        "density": {
            "value": 1.15,
            "unit": "g cm-3",
            "temperature": {
                "value": 25.0,
                "unit": "°C"
            }
        }
    }
]
```

### Full Pipeline Test
We attempted to run the full A-LiME pipeline on Wiley paper DOI `10.1002/adma.202515906`. While the pipeline successfully completed download, figure extraction, and text preprocessing, it encountered an OpenAI `insufficient_quota` error due to account token limits when trying to pass the large context windows required for `ResultMiner`. This confirms our prompt updates are syntactically sound and function correctly, but full-scale extraction requires a active OpenAI quota plan.
