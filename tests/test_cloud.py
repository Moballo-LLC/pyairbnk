"""Cloud API tests for pyairbnk."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import aiohttp
import pytest

from pyairbnk import (
    AIRBNK_VERSION,
    AirbnkCloudClient,
    AirbnkCloudError,
    AirbnkCloudSession,
)


class _MockResponse:
    """Minimal async response wrapper for cloud API tests."""

    def __init__(self, payload, *, status: int = 200):
        self.status = status
        self._payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def json(self, *, content_type=None):
        return self._payload


async def test_request_verification_code_preserves_plus_addressing() -> None:
    """Verification-code requests should preserve '+' email aliases."""

    session = SimpleNamespace(
        request=MagicMock(return_value=_MockResponse({"code": 200}))
    )
    client = AirbnkCloudClient(session)

    await client.async_request_verification_code("user+locks@example.com")

    request_kwargs = session.request.call_args.kwargs
    assert request_kwargs["params"]["loginAcct"] == "user+locks@example.com"
    assert request_kwargs["params"]["version"] == AIRBNK_VERSION
    assert request_kwargs["timeout"] is not None


async def test_authenticate_preserves_plus_addressing() -> None:
    """Token requests should preserve '+' email aliases."""

    session = SimpleNamespace(
        request=MagicMock(
            return_value=_MockResponse(
                {
                    "code": 200,
                    "data": {
                        "email": "user+locks@example.com",
                        "userId": "user-id",
                        "token": "token",
                    },
                }
            )
        )
    )
    client = AirbnkCloudClient(session)

    result = await client.async_authenticate("user+locks@example.com", "123456")

    assert result.email == "user+locks@example.com"
    request_kwargs = session.request.call_args.kwargs
    assert request_kwargs["params"]["loginAcct"] == "user+locks@example.com"


async def test_get_locks_filters_incomplete_and_non_lock_devices() -> None:
    """Cloud lock fetch should keep only complete supported lock records."""

    session = SimpleNamespace(
        request=MagicMock(
            return_value=_MockResponse(
                {
                    "code": 200,
                    "data": [
                        {
                            "sn": "LOCK-1",
                            "deviceName": "Front Gate",
                            "deviceType": "B100",
                            "hardwareVersion": "1",
                            "appKey": "app-key-1",
                            "newSninfo": "bootstrap-1",
                        },
                        {
                            "sn": "WIFI-1",
                            "deviceName": "Gateway",
                            "deviceType": "W100",
                            "hardwareVersion": "1",
                            "appKey": "app-key-2",
                            "newSninfo": "bootstrap-2",
                        },
                        None,
                        {
                            "sn": "missing-key",
                            "deviceType": "B100",
                            "appKey": None,
                            "newSninfo": "fixture",
                        },
                        {
                            "sn": "BROKEN-1",
                            "deviceName": "Broken",
                            "deviceType": "B100",
                        },
                    ],
                }
            )
        )
    )
    client = AirbnkCloudClient(session)

    locks = await client.async_get_locks(
        AirbnkCloudSession(
            email="user@example.com",
            user_id="user-id",
            token="token",
        )
    )

    assert [lock.serial_number for lock in locks] == ["LOCK-1"]
    assert locks[0].device_name == "Front Gate"


async def test_get_battery_profile_maps_voltage_curve() -> None:
    """Cloud voltage config should become a stored breakpoint profile."""

    session = SimpleNamespace(
        request=MagicMock(
            return_value=_MockResponse(
                {
                    "code": 200,
                    "data": {
                        "voltageCfg": [
                            None,
                            {
                                "fdeviceType": "B100",
                                "fhardwareVersion": "1",
                                "fvoltage1": 2.4,
                                "fvoltage2": 2.6,
                                "fvoltage3": 2.8,
                                "fvoltage4": 3.0,
                            },
                        ]
                    },
                }
            )
        )
    )
    client = AirbnkCloudClient(session)

    profile = await client.async_get_battery_profile(
        AirbnkCloudSession(
            email="user@example.com",
            user_id="user-id",
            token="token",
        ),
        lock_model="B100",
        hardware_version="1",
    )

    assert profile == [
        {"voltage": 2.4, "percent": 0.0},
        {"voltage": 2.6, "percent": 33.3},
        {"voltage": 2.8, "percent": 66.7},
        {"voltage": 3.0, "percent": 100.0},
    ]


async def test_async_call_raises_for_http_errors() -> None:
    """Non-200 responses should fail the cloud flow."""

    session = SimpleNamespace(
        request=MagicMock(return_value=_MockResponse({"code": 500}, status=500))
    )
    client = AirbnkCloudClient(session)

    with pytest.raises(AirbnkCloudError, match="HTTP 500"):
        await client._async_call("GET", "/test", {})  # noqa: SLF001


async def test_async_call_raises_with_info_field_message() -> None:
    """Cloud errors should surface the server's 'info' field."""

    session = SimpleNamespace(
        request=MagicMock(
            return_value=_MockResponse(
                {"code": 500, "info": "Update app:https://we-here.com/en/app.html "}
            )
        )
    )
    client = AirbnkCloudClient(session)

    with pytest.raises(AirbnkCloudError, match="Update app:"):
        await client._async_call("POST", "/test", {}, expect_data=False)  # noqa: SLF001


async def test_async_request_retries_after_timeout() -> None:
    """Transient transport failures should be retried once."""

    session = SimpleNamespace(
        request=MagicMock(side_effect=[TimeoutError(), _MockResponse({"code": 200})])
    )
    client = AirbnkCloudClient(session)

    result = await client._async_request("POST", "/test", {})  # noqa: SLF001

    assert result == {"code": 200}
    assert session.request.call_count == 2


async def test_async_request_falls_back_to_ipv4_after_shared_timeout() -> None:
    """Timeouts on the shared session should fall back to an IPv4 session."""

    shared_session = SimpleNamespace(request=MagicMock(side_effect=TimeoutError()))
    ipv4_session = SimpleNamespace(
        request=MagicMock(return_value=_MockResponse({"code": 200}))
    )
    client = AirbnkCloudClient(shared_session, ipv4_session=ipv4_session)

    result = await client._async_request("POST", "/test", {})  # noqa: SLF001

    assert result == {"code": 200}
    assert shared_session.request.call_count == 2
    assert ipv4_session.request.call_count == 1


async def test_async_request_raises_helpful_transport_error() -> None:
    """Repeated transport failures should raise a cloud error."""

    shared_session = SimpleNamespace(request=MagicMock(side_effect=TimeoutError()))
    ipv4_session = SimpleNamespace(
        request=MagicMock(
            side_effect=aiohttp.ClientConnectorError(
                connection_key=None,
                os_error=OSError("network down"),
            )
        )
    )
    client = AirbnkCloudClient(shared_session, ipv4_session=ipv4_session)

    with pytest.raises(AirbnkCloudError) as err:
        await client._async_request(
            "POST",
            "/api/lock/sms",
            {"loginAcct": "user@example.com"},
        )  # noqa: SLF001

    assert str(err.value) == "Could not reach the Airbnk cloud: Connection error"
    assert "user@example.com" not in str(err.value)


@pytest.mark.parametrize("payload", [None, [], "unexpected"])
async def test_cloud_rejects_non_object_responses(payload) -> None:
    session = SimpleNamespace(request=MagicMock(return_value=_MockResponse(payload)))
    with pytest.raises(AirbnkCloudError, match="invalid data"):
        await AirbnkCloudClient(session).async_request_verification_code(
            "fixture@example.com"
        )


@pytest.mark.parametrize(
    "data",
    [
        None,
        {},
        {"email": "user", "userId": 1, "token": None},
        {"email": "user", "userId": 1, "token": ["token"]},
        {"email": "user", "userId": True, "token": "token"},
    ],
)
async def test_login_rejects_incomplete_session(data) -> None:
    response = _MockResponse({"code": 200, "data": data})
    session = SimpleNamespace(request=MagicMock(return_value=response))
    with pytest.raises(AirbnkCloudError):
        await AirbnkCloudClient(session).async_authenticate("fixture@example.com", "0")


async def test_fallback_lock_name_does_not_expose_serial_in_repr() -> None:
    record = {
        "sn": "test-serial",
        "deviceType": "B100",
        "appKey": "a",
        "newSninfo": "s",
    }
    response = _MockResponse({"code": 200, "data": [record, {**record, "appKey": {}}]})
    client = AirbnkCloudClient(
        SimpleNamespace(request=MagicMock(return_value=response))
    )
    [lock] = await client.async_get_locks(AirbnkCloudSession("user", "1", "token"))
    assert lock.device_name == "test-serial"
    assert "test-serial" not in repr(lock)


async def test_overflowing_optional_voltage_uses_default_curve() -> None:
    row = {"fdeviceType": "B100", "fhardwareVersion": "1", "fvoltage1": 10**400}
    response = _MockResponse({"code": 200, "data": {"voltageCfg": [row]}})
    client = AirbnkCloudClient(
        SimpleNamespace(request=MagicMock(return_value=response))
    )
    assert (
        await client.async_get_battery_profile(
            AirbnkCloudSession("user", "1", "token"),
            lock_model="B100",
            hardware_version="1",
        )
        is None
    )


@pytest.mark.parametrize("records", [None, {}, [], ""])
async def test_empty_lock_list_remains_empty(records):
    response = _MockResponse({"code": 200, "data": records})
    client = AirbnkCloudClient(
        SimpleNamespace(request=MagicMock(return_value=response))
    )
    assert await client.async_get_locks(AirbnkCloudSession("user", "1", "token")) == []


@pytest.mark.parametrize("records", [{"unknown": True}, False, 0])
async def test_invalid_device_list_has_cloud_error(records):
    response = _MockResponse({"code": 200, "data": records})
    client = AirbnkCloudClient(
        SimpleNamespace(request=MagicMock(return_value=response))
    )
    with pytest.raises(AirbnkCloudError, match="invalid device list"):
        await client.async_get_locks(AirbnkCloudSession("user", "1", "token"))


@pytest.mark.parametrize("data", [None, [], {"voltageCfg": "invalid"}])
async def test_unavailable_voltage_configuration_uses_default(data):
    response = _MockResponse({"code": 200, "data": data})
    client = AirbnkCloudClient(
        SimpleNamespace(request=MagicMock(return_value=response))
    )
    assert (
        await client.async_get_battery_profile(
            AirbnkCloudSession("user", "1", "token"),
            lock_model="B100",
            hardware_version="1",
        )
        is None
    )
