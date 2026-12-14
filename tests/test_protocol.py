"""Protocol tests for pyairbnk."""

from __future__ import annotations

import pytest

from pyairbnk import (
    MODEL_PROFILES,
    OPERATION_LOCK,
    OPERATION_UNLOCK,
    AirbnkProtocolError,
    BatteryBreakpoint,
    battery_profile_from_legacy_thresholds,
    battery_profile_from_voltage_points,
    calculate_battery_percentage,
    decrypt_bootstrap,
    extract_manufacturer_payload,
    generate_operation_code,
    get_model_profile,
    parse_advertisement_data,
    parse_status_response,
    serial_numbers_match,
)

from .common import (
    build_advertisement_payload,
    build_bootstrap_fixture,
    build_status_payload,
)


def test_battery_percentage_uses_piecewise_profile() -> None:
    """Interpolate battery values against an arbitrary profile."""

    profile = (
        BatteryBreakpoint(2.3, 0.0),
        BatteryBreakpoint(2.5, 20.0),
        BatteryBreakpoint(2.7, 75.0),
        BatteryBreakpoint(2.9, 100.0),
    )

    assert calculate_battery_percentage(2.2, profile) == 0.0
    assert calculate_battery_percentage(2.6, profile) == 47.5
    assert calculate_battery_percentage(2.95, profile) == 100.0


def test_battery_profile_from_voltage_points_spreads_evenly() -> None:
    """Cloud voltage points should become evenly spaced percentages."""

    profile = battery_profile_from_voltage_points([2.4, 2.6, 2.8, 3.0])

    assert profile == (
        BatteryBreakpoint(2.4, 0.0),
        BatteryBreakpoint(2.6, 33.3),
        BatteryBreakpoint(2.8, 66.7),
        BatteryBreakpoint(3.0, 100.0),
    )


def test_bootstrap_can_be_decrypted() -> None:
    """Decrypted bootstrap data should recover the runtime keys."""

    fixture = build_bootstrap_fixture()
    bootstrap = decrypt_bootstrap(
        fixture["lock_sn"],
        fixture["new_sninfo"],
        fixture["app_key"],
    )

    assert bootstrap.lock_sn == fixture["lock_sn"]
    assert bootstrap.lock_model == fixture["lock_model"]
    assert bootstrap.profile == "b100"
    assert bootstrap.manufacturer_key == fixture["manufacturer_key"]
    assert bootstrap.binding_key == fixture["binding_key"]


def test_decrypt_bootstrap_accepts_provisional_m521_profile() -> None:
    """M521 bootstrap data should resolve to its provisional profile."""

    fixture = build_bootstrap_fixture(lock_model="M521")

    bootstrap = decrypt_bootstrap(
        fixture["lock_sn"],
        fixture["new_sninfo"],
        fixture["app_key"],
    )

    assert bootstrap.lock_model == "M521"
    assert bootstrap.profile == "m521"


def test_decrypt_bootstrap_accepts_unknown_airbnk_lock_profile() -> None:
    """Unknown non-empty model names should use the generic profile."""

    fixture = build_bootstrap_fixture(lock_model="Z999")

    bootstrap = decrypt_bootstrap(
        fixture["lock_sn"],
        fixture["new_sninfo"],
        fixture["app_key"],
    )
    operation = generate_operation_code(1, 42, bootstrap, timestamp=1_700_000_000)

    assert bootstrap.lock_model == "Z999"
    assert bootstrap.profile == "unknown_airbnk_lock"
    assert len(operation) == 36


def test_operation_code_generation_is_stable() -> None:
    """Generate a raw operation frame from a valid bootstrap."""

    fixture = build_bootstrap_fixture()
    bootstrap = decrypt_bootstrap(
        fixture["lock_sn"],
        fixture["new_sninfo"],
        fixture["app_key"],
    )

    operation = generate_operation_code(1, 42, bootstrap, timestamp=1_700_000_000)

    assert len(operation) == 36
    assert operation[:3] == b"\xaa\x10\x1a"


def test_m531_does_not_reverse_commands() -> None:
    """Identical synthetic credentials must yield the same command per intent."""
    commands = {}
    for model in ("B100", "M531"):
        fixture = build_bootstrap_fixture(lock_model=model)
        bootstrap = decrypt_bootstrap(
            fixture["lock_sn"], fixture["new_sninfo"], fixture["app_key"]
        )
        commands[model] = [
            generate_operation_code(op, 42, bootstrap, timestamp=1_700_000_000)
            for op in (OPERATION_LOCK, OPERATION_UNLOCK)
        ]
    assert commands["B100"][0] != commands["B100"][1]
    assert commands["M531"] == commands["B100"]


def test_legacy_thresholds_preserve_three_point_curve() -> None:
    """Legacy voltage thresholds should translate into 0/50/100 points."""

    profile = battery_profile_from_legacy_thresholds([2.5, 2.6, 2.9])

    assert profile == (
        BatteryBreakpoint(2.5, 0.0),
        BatteryBreakpoint(2.6, 50.0),
        BatteryBreakpoint(2.9, 100.0),
    )
    assert calculate_battery_percentage(2.55, profile) == 25.0


@pytest.mark.parametrize("flags,expected", [(0x42, 1), (0x52, 0), (0x62, 2)])
def test_m531_advert_matches_physical_state_and_status(
    flags: int, expected: int
) -> None:
    """Use the M531 aliases without changing the original state fields."""
    profile = get_model_profile("M531")
    assert profile.supports_remote_lock and profile.use_advertisement_state_aliases
    payload = bytearray(
        build_advertisement_payload(
            serial_fragment="M531TEST0", board_model=21, firmware_version=(1, 2, 4)
        )
    )
    payload[-2] = flags
    advert = parse_advertisement_data(
        bytes(payload),
        use_advertisement_state_aliases=profile.use_advertisement_state_aliases,
    )
    status = parse_status_response(build_status_payload(raw_state_nibble=flags >> 4))
    assert advert.lock_state == status.lock_state == expected
    assert advert.raw_state_bits == (flags >> 4) & 3
    assert advert.state_flags == flags
    assert not advert.opens_clockwise
    assert advert.raw_state_label == (
        "jammed" if expected == 2 else status.raw_state_label
    )


def test_advertisement_aliases_are_opt_in_and_preserve_orientation() -> None:
    """Protect all default state bytes and every non-alias on both orientations."""
    assert {p.key for p in MODEL_PROFILES if p.use_advertisement_state_aliases} == {
        "m531"
    }
    payload = bytearray(build_advertisement_payload())
    for flags in range(256):
        payload[-2] = flags
        original = parse_advertisement_data(bytes(payload))
        bits = (flags >> 4) & 3
        expected = 1 - bits if flags & 0x80 and bits < 2 else bits
        assert original.lock_state == expected
        enabled = parse_advertisement_data(
            bytes(payload), use_advertisement_state_aliases=True
        )
        assert enabled.state_flags == original.state_flags == flags
        assert enabled.opens_clockwise == original.opens_clockwise == bool(flags & 0x80)
        assert enabled.raw_state_bits == original.raw_state_bits == bits
        if ((flags >> 4) & 7) in (4, 5):
            assert enabled.lock_state == 1 - bits
        else:
            assert enabled == original


def test_parsers_decode_advert_and_status_frames() -> None:
    """Parse synthetic advert and status frames."""

    advert = build_advertisement_payload()
    parsed_advert = parse_advertisement_data(advert)
    assert parsed_advert.serial_number == "B100LOCK0"
    assert parsed_advert.voltage == 3.0

    status = build_status_payload()
    parsed_status = parse_status_response(status)
    assert parsed_status.lock_events == 1
    assert parsed_status.voltage == 3.0


def test_advertisement_matching_accepts_shorter_serial_fragment() -> None:
    """A BLE advert fragment should still match the configured full serial."""

    advert = build_advertisement_payload(serial_fragment="B100LOCK0")
    parsed_advert = parse_advertisement_data(
        advert,
        expected_lock_sn="B100LOCK00000001",
    )

    assert parsed_advert.serial_number == "B100LOCK0"
    assert serial_numbers_match("B100LOCK00000001", parsed_advert.serial_number)


def test_extract_manufacturer_payload_accepts_vendor_and_prefixed_records() -> None:
    """Manufacturer data should be recognized in either known wire format."""

    payload = build_advertisement_payload()
    assert extract_manufacturer_payload({0xBABA: payload[2:]}) == payload[2:]
    assert extract_manufacturer_payload({0x004C: payload}) == payload


def test_decrypt_bootstrap_rejects_missing_models() -> None:
    """Malformed bootstrap data without a model should fail closed."""

    fixture = build_bootstrap_fixture(lock_model="")

    try:
        decrypt_bootstrap(
            fixture["lock_sn"],
            fixture["new_sninfo"],
            fixture["app_key"],
        )
    except AirbnkProtocolError as err:
        assert "did not include a lock model" in str(err)
    else:
        raise AssertionError("missing model should raise")


@pytest.mark.parametrize("voltage", [float("nan"), float("inf"), -float("inf")])
def test_battery_profile_rejects_nonfinite_voltage(voltage) -> None:
    with pytest.raises(AirbnkProtocolError, match="finite"):
        battery_profile_from_voltage_points([2.4, voltage])


def test_invalid_bootstrap_key_is_a_protocol_error() -> None:
    fixture = build_bootstrap_fixture()
    with pytest.raises(AirbnkProtocolError):
        decrypt_bootstrap(fixture["lock_sn"], fixture["new_sninfo"], "x" * 21)
