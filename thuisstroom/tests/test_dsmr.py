import pytest

from app.sources.base import SourceError
from app.sources.dsmr import TelegramAssembler, check_crc, crc16, parse_telegram

BODY = "\r\n".join(
    [
        "/ISK5\\2M550T-1012",
        "",
        "1-3:0.2.8(50)",
        "0-0:1.0.0(261206173000W)",
        "1-0:1.8.1(001234.567*kWh)",
        "1-0:1.8.2(002345.678*kWh)",
        "1-0:2.8.1(000111.222*kWh)",
        "1-0:2.8.2(000333.444*kWh)",
        "0-0:96.14.0(0002)",
        "1-0:1.7.0(00.000*kW)",
        "1-0:2.7.0(01.523*kW)",
        "1-0:32.7.0(233.1*V)",
        "1-0:21.7.0(00.000*kW)",
        "1-0:22.7.0(01.523*kW)",
        "0-1:24.1.0(003)",
        "0-1:24.2.1(261206173000W)(02500.123*m3)",
        "!",
    ]
)


def telegram(body: str = BODY) -> str:
    return body + f"{crc16(body.encode()):04X}\r\n"


def test_crc16_reference_vector():
    assert crc16(b"123456789") == 0xBB3D


def test_parse_valid_telegram():
    r = parse_telegram(telegram())
    assert r.power_import_w == 0
    assert r.power_export_w == 1523
    assert r.net_power_w == -1523
    assert r.energy_import_t1_kwh == 1234.567
    assert r.energy_import_kwh == pytest.approx(3580.245)
    assert r.energy_export_kwh == pytest.approx(444.666)
    assert r.tariff == 2
    assert r.gas_m3 == 2500.123
    assert r.voltage_l1_v == 233.1
    assert r.power_l1_w == -1523


def test_bad_crc_rejected():
    t = telegram().replace("01.523", "09.523")
    assert check_crc(t) is False
    with pytest.raises(SourceError):
        parse_telegram(t)


def test_telegram_without_crc_is_accepted():
    assert check_crc(BODY) is None
    assert parse_telegram(BODY).power_export_w == 1523


def test_assembler_waits_for_start_and_completes():
    asm = TelegramAssembler()
    lines = ["1-0:1.8.1(000001.000*kWh)\r\n"] + [l + "\r\n" for l in telegram().split("\r\n")[:-1]]
    results = [asm.feed(l) for l in lines]
    complete = [r for r in results if r]
    assert len(complete) == 1
    assert check_crc(complete[0]) is True
