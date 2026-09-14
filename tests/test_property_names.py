"""Tests for the plotted-property vocabularies (property_fom / x_quantity)."""

import pytest

from libs.figure.property_names import (
    PROPERTY_FOMS, X_QUANTITIES, normalize_property_fom, normalize_x_quantity,
)


class TestPropertyFom:
    @pytest.mark.parametrize("stated,expected", [
        ("discharge capacity", "discharge_capacity"), ("Coulombic efficiency", "coulombic_efficiency"),
        ("CE", "coulombic_efficiency"), ("ionic_conductivity", "ionic_conductivity"),
        ("Ionic conductivity", "ionic_conductivity"), ("capacity retention", "capacity_retention"),
        ("specific capacitance", "specific_capacitance"), ("energy density", "energy_density"),
        ("overpotential", "overpotential"), ("Nyquist impedance", "impedance"),
    ])
    def test_model_choice_is_canonicalised(self, stated, expected):
        canonical, as_stated = normalize_property_fom([stated])
        assert canonical == [expected] and as_stated == [stated]
        assert expected in PROPERTY_FOMS

    @pytest.mark.parametrize("label,unit,expected", [
        ("Specific capacity", "mAh g-1", "specific_capacity"),
        ("Areal capacity", "mAh cm-2", "areal_capacity"),
        ("ΔC / %", "%", "capacitance_retention"),
        ("Capacitance retention (%)", "%", "capacitance_retention"),
        ("Capacity retention", "%", "capacity_retention"),
        ("Efficiency (%)", "%", "coulombic_efficiency"),
        ("C / F cm⁻³", "F cm⁻³", "volumetric_capacitance"),
        ("Energy density", "Wh/kg", "energy_density"),
        ("-Z'' (Ohm)", "Ohm", "impedance"),
        ("dV/dlog(w)", "cm³ g⁻¹ nm⁻¹", "pore_size_distribution"),
        ("Current density", "A/g", "current_density"),
        ("σ", "mS cm-1", "ionic_conductivity"),
        ("Potential vs Li/Li+", "V", "voltage"),
    ])
    def test_inferred_from_axis_when_model_gave_nothing(self, label, unit, expected):
        canonical, as_stated = normalize_property_fom([], label, unit)
        assert canonical == [expected]
        assert as_stated == [label]

    def test_dual_axis_keeps_both(self):
        assert normalize_property_fom(["capacity", "CE"])[0] == ["specific_capacity", "coulombic_efficiency"]

    def test_unknown_is_other_and_text_kept(self):
        assert normalize_property_fom(["banana"], "Banana index", "bn") == (["other"], ["banana"])
        assert normalize_property_fom([], "Wobble", "wb") == (["other"], ["Wobble"])

    def test_nothing_at_all_is_empty(self):
        assert normalize_property_fom(None) == ([], [])


class TestXQuantity:
    @pytest.mark.parametrize("value,label,unit,expected", [
        (None, "Cycle number", None, "cycle_number"), (None, "Voltage (V)", "V", "voltage"),
        ("c-rate", None, None, "c_rate"), (None, "t / day", "day", "time"), (None, "Time (h)", "h", "time"),
        (None, "Power density (W/kg)", "W/kg", "power_density"), (None, "Pore Width (nm)", "nm", "pore_width"),
        (None, "Z' (Ohm)", "Ohm", "real_impedance"), (None, "Temperature (°C)", "°C", "temperature"),
        (None, "Current density (A g-1)", "A g-1", "current_density"), (None, "Sample", None, "category"),
        ("cycle_number", "Voltage", "V", "cycle_number"),   # an explicit valid choice wins over the label
        (None, "Banana index", "bn", "other"), (None, None, None, None),
    ])
    def test_x_quantity(self, value, label, unit, expected):
        assert normalize_x_quantity(value, label, unit) == expected
        if expected: assert expected in X_QUANTITIES


class TestRefinementByUnit:
    """Choices the model made on a real figure, sharpened by the axis unit."""

    @pytest.mark.parametrize("choice,unit,expected", [
        ("current", "A/g", "current_density"),            # panel A, CV curves
        ("specific_capacitance", "F cm-3", "volumetric_capacitance"),   # panel C
        ("specific_capacity", "mAh cm-2", "areal_capacity"),
        ("specific_capacity", "mAh g-1", "specific_capacity"),    # already right: unchanged
        ("current", "mA", "current"),                       # bare current: unchanged
        ("impedance", "A/g", "impedance"),                  # no refinement family: unchanged
    ])
    def test_refined_when_unit_is_more_specific(self, choice, unit, expected):
        assert normalize_property_fom([choice], None, unit)[0] == [expected]


class TestDegreeSign:
    """``_key`` strips "°", which is all that separates °C (temperature) from C (C-rate)."""

    def test_temperature_unit_without_a_label(self):
        assert normalize_x_quantity(None, "", "°C") == "temperature"
        assert normalize_x_quantity(None, "", "℃") == "temperature"
        assert normalize_x_quantity(None, "", "C") == "c_rate"

    def test_bare_degree_is_contact_angle(self):
        assert normalize_property_fom(None, "θ", "°") == (["contact_angle"], ["θ"])
