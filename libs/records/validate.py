"""Plausibility bounds for a measured value, in its property's canonical unit.

Table data is dirty in ways a schema cannot catch. Two failure modes are
common enough to be worth checking for:

* a dropped exponent — Table 3 of a well-known review lists a composite
  polymer electrolyte at ``1.12`` S cm⁻¹, five orders of magnitude above any
  real polymer electrolyte, because the ``× 10⁻⁴`` was lost in typesetting;
* a superscript citation fused into the number by a PDF text layer, turning
  78 °C into 7821 °C.

Neither is recoverable — the true value is not in the source — so nothing is
dropped or silently corrected. The measurement is kept with a warning, which
travels into ``alime:warning`` on the graph and shows up in the monitor
report as something a human should look at.
"""

from __future__ import annotations

# property -> (low, high) in the canonical unit from libs.figure.property_units.
# Bounds are deliberately wide: they exist to catch values that are wrong by
# orders of magnitude, not to referee the literature.
PLAUSIBLE_RANGES = {
    "ionic_conductivity": (1e-12, 1.0),            # S/cm; 1 S/cm beats any electrolyte
    "electronic_conductivity": (1e-16, 1e6),       # S/cm
    "electrical_conductivity": (1e-16, 1e6),       # S/cm
    "transference_number": (0.0, 1.0),             # dimensionless by definition
    "specific_capacity": (0.0, 4000.0),            # mAh/g; Li metal is ~3860
    "discharge_capacity": (0.0, 4000.0),
    "charge_capacity": (0.0, 4000.0),
    "areal_capacity": (0.0, 100.0),                # mAh/cm2
    "volumetric_capacity": (0.0, 5000.0),          # mAh/cm3
    "specific_capacitance": (0.0, 5000.0),         # F/g
    "coulombic_efficiency": (0.0, 105.0),          # %; a little over 100 happens
    "energy_efficiency": (0.0, 105.0),
    "voltage_efficiency": (0.0, 105.0),
    "capacity_retention": (0.0, 150.0),            # %
    "capacitance_retention": (0.0, 150.0),
    "energy_density": (0.0, 5000.0),               # Wh/kg
    "power_density": (0.0, 1e6),                   # W/kg
    "diffusion_coefficient": (1e-20, 1e-2),        # cm2/s
    "viscosity": (0.0, 1e6),                       # mPa.s
    "voltage": (-10.0, 10.0),                      # V
    "open_circuit_voltage": (-10.0, 10.0),
    "electrochemical_stability_window": (0.0, 10.0),
    "oxidative_stability": (0.0, 10.0),
    "reductive_stability": (-5.0, 10.0),
    "overpotential": (-5000.0, 5000.0),            # mV
    "thermal_conductivity": (0.0, 5000.0),         # W/m/K
    "surface_area": (0.0, 5000.0),                 # m2/g
    "contact_angle": (0.0, 180.0),                 # degrees
    "melting_point": (-200.0, 600.0),              # °C
    "boiling_point": (-100.0, 1000.0),
    "flash_point": (-100.0, 600.0),
    "glass_transition_temperature": (-150.0, 500.0),
    "decomposition_temperature": (0.0, 1200.0),
    "density": (0.1, 25.0),                        # g/cm3
    "vapor_pressure": (0.0, 1e6),                  # hPa
    "dielectric_constant": (1.0, 300.0),           # dimensionless
    "donor_number": (0.0, 100.0),                  # kcal/mol
    "molecular_weight": (1.0, 1e7),                # g/mol
    "crystallinity": (0.0, 100.0),                 # %
    "porosity": (0.0, 100.0),                      # %
    "electrolyte_uptake": (0.0, 2000.0),           # %
    "activation_energy": (0.0, 20.0),              # eV
    "tensile_strength": (0.0, 1e4),                # MPa
    "youngs_modulus": (0.0, 1e6),                  # MPa
    "elongation_at_break": (0.0, 5000.0),          # %
}

# Properties whose canonical unit is unambiguous, so a value arriving with no
# unit at all is suspicious rather than merely unannotated.
_UNIT_EXPECTED = frozenset({
    "ionic_conductivity", "electronic_conductivity", "electrical_conductivity", "specific_capacity",
    "discharge_capacity", "charge_capacity", "areal_capacity",
    "specific_capacitance", "energy_density", "power_density",
    "diffusion_coefficient", "viscosity", "thermal_conductivity",
    "density", "vapor_pressure", "molecular_weight", "activation_energy",
    "donor_number", "tensile_strength", "youngs_modulus", "solubility",
})


def validate_measurement(measurement: dict) -> list[str]:
    """Warnings about one normalised measurement. Empty means nothing suspect."""
    warnings: list[str] = []
    fom = measurement.get("property_fom")
    value = measurement.get("value")
    unit = measurement.get("unit")
    canonical = measurement.get("canonical_value")
    canonical_unit = measurement.get("canonical_unit")

    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return warnings

    if fom in _UNIT_EXPECTED and not unit:
        warnings.append(
            f"{fom} reported without a unit; the value could not be converted "
            "to a comparable scale."
        )

    bounds = PLAUSIBLE_RANGES.get(fom)
    if bounds is None:
        return warnings

    # Check the canonical value when there is one; otherwise the reported
    # number is only comparable to the bounds if it is already in the
    # canonical unit, so an unconvertible value is left unchecked.
    if canonical is None:
        if unit:
            return warnings
        if fom in _UNIT_EXPECTED:
            return warnings
        canonical, canonical_unit = float(value), canonical_unit

    low, high = bounds
    if not (low <= canonical <= high):
        stated = measurement.get("value_as_stated")
        warnings.append(
            f"{fom} of {canonical:g} {canonical_unit or ''}".rstrip() +
            f" is outside the plausible range {low:g}–{high:g}"
            + (f" (stated as {stated!r})" if stated else "")
            + ". A dropped exponent or a citation marker read as digits is the "
              "usual cause; the value is kept as extracted."
        )
    return warnings


__all__ = ["PLAUSIBLE_RANGES", "validate_measurement"]
