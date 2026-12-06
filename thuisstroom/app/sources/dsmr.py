"""DSMR-telegrammen van de P1-poort lezen en ontleden.

Werkt voor DSMR 4 en 5 (Nederlandse meters sinds ongeveer 2012). Een telegram
begint met ``/`` en eindigt met ``!`` plus een CRC16-controlegetal. Ondersteunt
twee aansluitingen:

* ``dsmr_serial``: een P1-USB-kabel direct aan de pc of Raspberry Pi.
* ``dsmr_tcp``: een ESP32/ESP8266 met ESPHome (stream server) of ser2net die
  de ruwe telegrammen via TCP doorgeeft.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import datetime, timezone

from app.models import MeterReading
from app.sources.base import MeterSource, SourceError

log = logging.getLogger(__name__)

STALE_AFTER_SECONDS = 30

_LINE = re.compile(r"^(\d+-\d+:\d+\.\d+\.\d+)((?:\([^)]*\))+)\s*$")
_VALUE = re.compile(r"\(([^)]*)\)")


def crc16(data: bytes) -> int:
    """CRC16/ARC zoals DSMR 4+ die gebruikt."""
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def check_crc(telegram: str) -> bool | None:
    """True/False bij een telegram met CRC, None als er geen CRC is (DSMR 2/3)."""
    idx = telegram.rfind("!")
    if idx < 0:
        return False
    given = telegram[idx + 1 :].strip()
    if not given:
        return None
    try:
        expected = int(given[:4], 16)
    except ValueError:
        return False
    return crc16(telegram[: idx + 1].encode("ascii", errors="replace")) == expected


def _num(raw: str) -> float | None:
    raw = raw.split("*", 1)[0]
    try:
        return float(raw)
    except ValueError:
        return None


def parse_telegram(telegram: str, verify_crc: bool = True) -> MeterReading:
    if verify_crc and check_crc(telegram) is False:
        raise SourceError("DSMR-telegram heeft een ongeldige CRC")

    values: dict[str, list[str]] = {}
    for line in telegram.splitlines():
        m = _LINE.match(line.strip())
        if m:
            values[m.group(1)] = _VALUE.findall(m.group(2))

    def first(code: str) -> float | None:
        v = values.get(code)
        return _num(v[0]) if v else None

    def kw_to_w(code: str) -> float | None:
        v = first(code)
        return None if v is None else round(v * 1000.0, 1)

    gas = None
    for code, vals in values.items():
        # 0-n:24.2.1 (NL) of 0-n:24.2.3 (BE): laatste waarde is de gasstand.
        if re.match(r"0-\d:24\.2\.[13]$", code) and vals and vals[-1].endswith("m3"):
            gas = _num(vals[-1])

    def phase(imp: str, exp: str) -> float | None:
        a, b = kw_to_w(imp), kw_to_w(exp)
        if a is None and b is None:
            return None
        return round((a or 0.0) - (b or 0.0), 1)

    import_w = kw_to_w("1-0:1.7.0")
    export_w = kw_to_w("1-0:2.7.0")
    if import_w is None and export_w is None:
        raise SourceError("DSMR-telegram bevat geen actueel vermogen (1.7.0/2.7.0)")

    tariff = first("0-0:96.14.0")
    return MeterReading(
        power_import_w=import_w or 0.0,
        power_export_w=export_w or 0.0,
        energy_import_t1_kwh=first("1-0:1.8.1"),
        energy_import_t2_kwh=first("1-0:1.8.2"),
        energy_export_t1_kwh=first("1-0:2.8.1"),
        energy_export_t2_kwh=first("1-0:2.8.2"),
        tariff=int(tariff) if tariff is not None else None,
        gas_m3=gas,
        voltage_l1_v=first("1-0:32.7.0"),
        voltage_l2_v=first("1-0:52.7.0"),
        voltage_l3_v=first("1-0:72.7.0"),
        power_l1_w=phase("1-0:21.7.0", "1-0:22.7.0"),
        power_l2_w=phase("1-0:41.7.0", "1-0:42.7.0"),
        power_l3_w=phase("1-0:61.7.0", "1-0:62.7.0"),
        ts=datetime.now(timezone.utc),
    )


class TelegramAssembler:
    """Plakt binnenkomende regels aan elkaar tot complete telegrammen."""

    def __init__(self) -> None:
        self._buf: list[str] | None = None

    def feed(self, line: str) -> str | None:
        line = line.rstrip("\r\n")
        if line.startswith("/"):
            self._buf = [line]
            return None
        if self._buf is None:
            return None  # midden in een telegram aangesloten: wachten op het begin
        self._buf.append(line)
        if line.startswith("!"):
            telegram = "\r\n".join(self._buf)
            self._buf = None
            return telegram
        return None


class DsmrStreamSource(MeterSource):
    """Leest continu telegrammen in de achtergrond en geeft de laatste terug."""

    name = "dsmr"

    def __init__(self) -> None:
        self._latest: MeterReading | None = None
        self._latest_at = 0.0
        self._task: asyncio.Task | None = None
        self.last_error: str | None = None
        self.telegrams = 0
        self.bad_telegrams = 0

    async def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name=f"{self.name}-reader")

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass

    def handle_telegram(self, telegram: str) -> None:
        # DSMR 4+ telegrammen hebben altijd een CRC; die moet kloppen.
        try:
            reading = parse_telegram(telegram)
        except SourceError as exc:
            self.bad_telegrams += 1
            self.last_error = str(exc)
            return
        self.telegrams += 1
        self._latest, self._latest_at = reading, time.monotonic()

    async def _run(self) -> None:
        backoff = 2.0
        while True:
            try:
                await self._read_stream()
                backoff = 2.0
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - altijd opnieuw proberen
                self.last_error = f"{type(exc).__name__}: {exc}"
                log.warning("P1-verbinding verbroken (%s), opnieuw over %.0fs", exc, backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 60.0)

    async def _read_stream(self) -> None:  # pragma: no cover - per subklasse
        raise NotImplementedError

    async def read(self) -> MeterReading:
        if self._latest is None:
            raise SourceError(self.last_error or "Nog geen P1-telegram ontvangen")
        if time.monotonic() - self._latest_at > STALE_AFTER_SECONDS:
            raise SourceError("Laatste P1-telegram is te oud; verbinding controleren")
        return self._latest

    def describe(self) -> dict:
        return {
            "type": self.name,
            "telegrams": self.telegrams,
            "bad_telegrams": self.bad_telegrams,
            "last_error": self.last_error,
        }


class DsmrTcpSource(DsmrStreamSource):
    name = "dsmr_tcp"

    def __init__(self, host: str, port: int) -> None:
        super().__init__()
        self.host, self.port = host, port

    async def _read_stream(self) -> None:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), timeout=10
        )
        log.info("Verbonden met P1-stream op %s:%s", self.host, self.port)
        asm = TelegramAssembler()
        try:
            while True:
                raw = await asyncio.wait_for(reader.readline(), timeout=STALE_AFTER_SECONDS)
                if not raw:
                    raise ConnectionError("verbinding gesloten door de P1-lezer")
                telegram = asm.feed(raw.decode("ascii", errors="replace"))
                if telegram:
                    self.handle_telegram(telegram)
        finally:
            writer.close()

    def describe(self) -> dict:
        return {**super().describe(), "host": self.host, "port": self.port}


class DsmrSerialSource(DsmrStreamSource):
    name = "dsmr_serial"

    def __init__(self, port: str, baudrate: int = 115200) -> None:
        super().__init__()
        self.port, self.baudrate = port, baudrate

    async def _read_stream(self) -> None:
        import serial  # pyserial; pas hier importeren zodat het optioneel blijft

        # DSMR 4/5: 115200 8N1. Oude DSMR 2.2-meters: 9600 7E1.
        old = self.baudrate == 9600
        ser = serial.Serial(
            self.port,
            self.baudrate,
            bytesize=serial.SEVENBITS if old else serial.EIGHTBITS,
            parity=serial.PARITY_EVEN if old else serial.PARITY_NONE,
            timeout=STALE_AFTER_SECONDS,
        )
        log.info("P1-kabel geopend op %s (%s baud)", self.port, self.baudrate)
        asm = TelegramAssembler()
        try:
            while True:
                raw = await asyncio.to_thread(ser.readline)
                if not raw:
                    raise TimeoutError("geen data van de P1-kabel")
                telegram = asm.feed(raw.decode("ascii", errors="replace"))
                if telegram:
                    self.handle_telegram(telegram)
        finally:
            ser.close()

    def describe(self) -> dict:
        return {**super().describe(), "port": self.port, "baudrate": self.baudrate}
