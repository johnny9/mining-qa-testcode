from __future__ import annotations

import asyncio
import inspect
import json
import time
from collections.abc import Mapping
from typing import Any

from miner_testcode import capabilities as caps
from miner_testcode.errors import DeviceError, InterfaceError
from miner_testcode.testcase import MinerTestCase


def _per_asic_hashrates(info: Mapping[str, Any]) -> list[float]:
    monitor = info.get("hashrateMonitor")
    if not isinstance(monitor, Mapping):
        return []
    asics = monitor.get("asics")
    if not isinstance(asics, list):
        return []
    rates: list[float] = []
    for entry in asics:
        if isinstance(entry, Mapping) and entry.get("total") is not None:
            rates.append(float(entry["total"]))
    return rates


def _fault_detail(info: Mapping[str, Any]) -> str | None:
    if info.get("hardware_fault"):
        return f"hardware_fault={info.get('hardware_fault')!r}"
    if info.get("power_fault"):
        return f"power_fault={info.get('power_fault')!r}"
    if info.get("overheat_mode"):
        return f"overheat_mode={info.get('overheat_mode')!r}"
    health = info.get("asicHealth")
    if isinstance(health, Mapping):
        if int(health.get("lastFaultCode") or 0) != 0:
            return f"lastFaultCode={health.get('lastFaultCode')!r}"
        if str(health.get("lifecycle") or "").upper() == "FAULT":
            return "lifecycle=FAULT"
    return None


def _is_safe_off(info: Mapping[str, Any]) -> bool:
    if not bool(info.get("miningPaused", False)):
        return False
    if float(info.get("hashRate") or 0.0) != 0.0:
        return False
    core_mv = info.get("coreVoltageActual")
    if core_mv is not None and float(core_mv) >= 200.0:
        return False
    return True


def _is_healthy_mining(
    info: Mapping[str, Any],
    *,
    min_hashrate_ghs: float,
    require_work: bool = False,
) -> bool:
    if bool(info.get("miningPaused", False)) or _fault_detail(info) is not None:
        return False
    if float(info.get("hashRate") or 0.0) < min_hashrate_ghs:
        return False
    rates = _per_asic_hashrates(info)
    if rates and not all(rate > 0.0 for rate in rates):
        return False
    if require_work and "workReceived" in info and int(info.get("workReceived") or 0) <= 0:
        return False
    return True


def _sanitized_snapshot(info: Mapping[str, Any]) -> dict[str, Any]:
    fields = (
        "version",
        "boardVersion",
        "ASICModel",
        "runningPartition",
        "uptimeSeconds",
        "miningPaused",
        "hashRate",
        "hashRate_1m",
        "sharesAccepted",
        "sharesRejected",
        "poolDifficulty",
        "asicDifficulty",
        "workReceived",
        "coreVoltageActual",
        "totalHashes",
        "actualFrequency",
        "temp",
        "vrTemp",
        "fanrpm",
        "fanspeed",
        "power",
    )
    snap = {key: info[key] for key in fields if key in info}
    snap["per_asic_ghs"] = _per_asic_hashrates(info)
    snap["fault"] = _fault_detail(info)
    snap["asic_status"] = info.get("asic_status")
    return snap


class PauseResumeRegressionTest(MinerTestCase):
    """Exercise normal pause/resume, cold-boot pause recovery, and restart."""

    class_scoped_lifecycle = True
    required_capabilities = frozenset({caps.API, caps.MINING_STATE})

    def _class_fixture(self) -> None:
        """Synthetic method name used for the shared artifact lifecycle."""

    @classmethod
    async def _drain_class_cleanups(cls) -> None:
        errors: list[BaseException] = []
        while cls._fixture_owner._cleanups:
            function, args, kwargs = cls._fixture_owner._cleanups.pop()
            try:
                result = function(*args, **kwargs)
                if inspect.isawaitable(result):
                    await result
            except BaseException as exc:
                errors.append(exc)
        if errors:
            raise ExceptionGroup("class-scoped pause/resume cleanup failed", errors)

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._ordered_case_failed = False
        cls._class_runner = asyncio.Runner()
        cls._fixture_owner = cls("_class_fixture")
        cls._fixture_owner._context = cls._class_context
        cls._evidence: dict[str, Any] = {}
        try:
            cls._class_runner.run(MinerTestCase.asyncSetUp(cls._fixture_owner))
            cls._fixture_owner.chart("Pause and resume regression suite started")
        except BaseException:
            try:
                cls._class_runner.run(cls._drain_class_cleanups())
            finally:
                cls._class_runner.close()
            raise

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            if hasattr(cls, "_fixture_owner") and hasattr(cls._fixture_owner, "artifacts"):
                (cls._fixture_owner.artifacts.path / "pause-resume-regression.json").write_text(
                    json.dumps(cls._evidence, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8",
                )
        finally:
            try:
                cls._class_runner.run(cls._drain_class_cleanups())
            finally:
                cls._class_runner.close()
                super().tearDownClass()

    def setUp(self) -> None:
        super().setUp()
        if type(self)._ordered_case_failed:
            self.skipTest("an earlier ordered pause/resume case failed")

    async def asyncSetUp(self) -> None:
        owner = type(self)._fixture_owner
        self._context = owner._context
        self.artifacts = owner.artifacts
        self.logger = owner.logger
        self.device = owner.device
        self.baseline = owner.baseline

    def _run_ordered(self, coroutine: Any) -> Any:
        try:
            return self.__class__._class_runner.run(coroutine)
        except BaseException:
            self.__class__._ordered_case_failed = True
            raise

    def _require_writable(self) -> None:
        if getattr(self.device, "read_only", False):
            raise DeviceError(
                f"device {self.device.name!r} is read_only; pause/resume regression requires write access"
            )

    def _config(self) -> dict[str, Any]:
        raw = self.settings_for("pause_resume_regression")
        return {
            "min_hashrate_ghs": float(raw.get("min_hashrate_ghs", 100.0)),
            "pause_timeout": float(raw.get("pause_timeout", 60.0)),
            "resume_timeout": float(raw.get("resume_timeout", 180.0)),
            "cold_boot_window_seconds": float(raw.get("cold_boot_window_seconds", 15.0)),
            "pause_hold_seconds": float(raw.get("pause_hold_seconds", 3.0)),
            "require_accepted_share": bool(raw.get("require_accepted_share", False)),
            "accepted_share_timeout": float(raw.get("accepted_share_timeout", 240.0)),
            "poll_interval": float(raw.get("poll_interval", 0.5)),
            "mining_poll_interval": float(raw.get("mining_poll_interval", 1.0)),
            "restart_settle_seconds": float(raw.get("restart_settle_seconds", 2.0)),
        }

    async def _poll_info(
        self,
        *,
        predicate: Any,
        timeout: float,
        interval: float,
        description: str,
        fail_on_fault: bool = True,
    ) -> Mapping[str, Any]:
        deadline = time.monotonic() + timeout
        last_info: Mapping[str, Any] | None = None
        while time.monotonic() < deadline:
            try:
                info = await self.device.current_info()
                last_info = info
                if fail_on_fault:
                    fault = _fault_detail(info)
                    if fault is not None:
                        self.fail(f"{description}: device reported {fault}")
                if predicate(info):
                    return info
            except (InterfaceError, OSError, TimeoutError):
                pass
            await asyncio.sleep(interval)
        detail = _sanitized_snapshot(last_info) if last_info is not None else None
        self.fail(f"timed out waiting for {description}; last={detail}")

    async def _pause_to_safe_off(self, cfg: Mapping[str, Any]) -> tuple[Mapping[str, Any], float]:
        started = time.monotonic()
        await self.device.api.post_json("/api/system/pause")
        paused = await self._poll_info(
            predicate=_is_safe_off,
            timeout=cfg["pause_timeout"],
            interval=cfg["poll_interval"],
            description="safe-off after pause",
        )
        return paused, time.monotonic() - started

    async def _trigger_restart(self, cfg: Mapping[str, Any]) -> None:
        try:
            await self.device.api.post_json("/api/system/restart")
        except (InterfaceError, OSError, TimeoutError):
            pass
        if cfg["restart_settle_seconds"] > 0:
            await asyncio.sleep(cfg["restart_settle_seconds"])

    async def _wait_healthy_and_optional_share(
        self,
        cfg: Mapping[str, Any],
        *,
        label: str,
        prior_shares: int = 0,
        prior_hashes: float | None = None,
        require_work: bool = False,
    ) -> Mapping[str, Any]:
        seen_reset = False

        def ready(info: Mapping[str, Any]) -> bool:
            nonlocal seen_reset
            if not _is_healthy_mining(
                info,
                min_hashrate_ghs=cfg["min_hashrate_ghs"],
                require_work=require_work,
            ):
                return False
            if prior_hashes is not None and "totalHashes" in info:
                if float(info.get("totalHashes") or 0.0) <= prior_hashes:
                    return False
            if cfg["require_accepted_share"]:
                accepted = int(info.get("sharesAccepted") or 0)
                if accepted < prior_shares:
                    seen_reset = True
                target = 1 if seen_reset else (prior_shares + 1)
                if accepted < target:
                    return False
            return True

        timeout = (
            max(cfg["resume_timeout"], cfg["accepted_share_timeout"])
            if cfg["require_accepted_share"]
            else cfg["resume_timeout"]
        )
        return await self._poll_info(
            predicate=ready,
            timeout=timeout,
            interval=cfg["mining_poll_interval"],
            description=label,
        )

    def test_01_normal_pause_and_resume(self) -> None:
        self._run_ordered(self._case_01_normal_pause_and_resume())

    async def _case_01_normal_pause_and_resume(self) -> None:
        self._require_writable()
        cfg = self._config()
        baseline = await self._poll_info(
            predicate=lambda info: _is_healthy_mining(
                info, min_hashrate_ghs=cfg["min_hashrate_ghs"]
            ),
            timeout=cfg["resume_timeout"],
            interval=cfg["mining_poll_interval"],
            description="initial healthy mining before normal pause",
        )
        first, latency = await self._pause_to_safe_off(cfg)
        await asyncio.sleep(cfg["pause_hold_seconds"])
        held = await self.device.current_info()
        self.assertTrue(_is_safe_off(held), "device did not remain in safe-off while paused")
        self.assertIsNone(_fault_detail(held), "unexpected fault while paused")
        if "totalHashes" in first and "totalHashes" in held:
            self.assertEqual(
                first["totalHashes"],
                held["totalHashes"],
                "cumulative totalHashes changed while paused",
            )
        if float(first.get("hashRate_1m") or 0.0) > 0.0 and "hashRate_1m" in held:
            self.assertEqual(
                first["hashRate_1m"],
                held["hashRate_1m"],
                "1m hashrate history changed while paused",
            )
        if "fanrpm" in held:
            self.assertGreater(int(held["fanrpm"] or 0), 0, "fan stalled while paused")

        self.chart(f"Normal pause verified in {latency:.2f}s", status="good")
        await self.device.api.post_json("/api/system/resume")
        resumed = await self._wait_healthy_and_optional_share(
            cfg,
            label="healthy mining after normal resume",
            prior_shares=int(held.get("sharesAccepted") or 0),
            prior_hashes=(
                float(held["totalHashes"]) if "totalHashes" in held else None
            ),
        )
        self.chart(
            f"Normal resume verified ({float(resumed.get('hashRate') or 0.0):.0f} GH/s)",
            status="good",
        )
        self.__class__._evidence["normal_pause_resume"] = {
            "baseline": _sanitized_snapshot(baseline),
            "pause_latency_seconds": round(latency, 2),
            "paused_first": _sanitized_snapshot(first),
            "paused_held": _sanitized_snapshot(held),
            "resumed": _sanitized_snapshot(resumed),
        }

    def test_02_cold_boot_pause_and_resume(self) -> None:
        self._run_ordered(self._case_02_cold_boot_pause_and_resume())

    async def _case_02_cold_boot_pause_and_resume(self) -> None:
        self._require_writable()
        cfg = self._config()
        pre_restart, _ = await self._pause_to_safe_off(cfg)
        prev_uptime = int(pre_restart.get("uptimeSeconds") or 0)
        await self._trigger_restart(cfg)

        def in_cold_boot_window(info: Mapping[str, Any]) -> bool:
            uptime = int(info.get("uptimeSeconds") or 0)
            if prev_uptime > 0 and uptime >= prev_uptime:
                return False
            return (
                uptime <= cfg["cold_boot_window_seconds"]
                and float(info.get("hashRate") or 0.0) == 0.0
                and int(info.get("workReceived") or 0) == 0
            )

        boot_sample = await self._poll_info(
            predicate=in_cold_boot_window,
            timeout=cfg["resume_timeout"],
            interval=cfg["poll_interval"],
            description="cold-boot HTTP startup window after restart",
        )
        self.chart(
            f"Caught cold-boot startup window (uptime={boot_sample.get('uptimeSeconds')}s); pausing"
        )
        paused, latency = await self._pause_to_safe_off(cfg)
        self.assertIsNone(_fault_detail(paused), "cold-boot pause latched a fault")
        self.assertFalse(
            paused.get("asic_status"),
            f"cold-boot pause set unexpected asic_status={paused.get('asic_status')!r}",
        )
        await asyncio.sleep(cfg["pause_hold_seconds"])
        await self.device.api.post_json("/api/system/resume")
        recovered = await self._wait_healthy_and_optional_share(
            cfg,
            label="healthy mining after cold-boot pause and resume",
            prior_shares=0,
            prior_hashes=(
                float(paused["totalHashes"]) if "totalHashes" in paused else None
            ),
            require_work=True,
        )
        if "poolDifficulty" in recovered:
            self.assertGreater(
                float(recovered.get("poolDifficulty") or 0.0),
                0.0,
                "poolDifficulty remained zero after cold-boot pause resume",
            )
        self.chart(
            f"Cold-boot pause/resume verified ({float(recovered.get('hashRate') or 0.0):.0f} GH/s)",
            status="good",
        )
        self.__class__._evidence["cold_boot_pause_resume"] = {
            "boot_sample": _sanitized_snapshot(boot_sample),
            "pause_latency_seconds": round(latency, 2),
            "paused_sample": _sanitized_snapshot(paused),
            "recovered_sample": _sanitized_snapshot(recovered),
        }

    def test_03_clean_restart_recovers_mining(self) -> None:
        self._run_ordered(self._case_03_clean_restart_recovers_mining())

    async def _case_03_clean_restart_recovers_mining(self) -> None:
        self._require_writable()
        cfg = self._config()
        pre_restart, _ = await self._pause_to_safe_off(cfg)
        prev_uptime = int(pre_restart.get("uptimeSeconds") or 0)
        await self._trigger_restart(cfg)
        await self._poll_info(
            predicate=lambda info: prev_uptime == 0
            or int(info.get("uptimeSeconds") or 0) < prev_uptime,
            timeout=cfg["resume_timeout"],
            interval=cfg["mining_poll_interval"],
            description="reboot uptime reset after clean restart",
        )
        recovered = await self._wait_healthy_and_optional_share(
            cfg,
            label="healthy mining after clean restart",
            prior_shares=0,
            prior_hashes=(
                float(pre_restart["totalHashes"])
                if "totalHashes" in pre_restart
                else None
            ),
            require_work=True,
        )
        self.chart(
            f"Clean restart verified ({float(recovered.get('hashRate') or 0.0):.0f} GH/s)",
            status="good",
        )
        self.__class__._evidence["clean_restart"] = {
            "pre_restart": _sanitized_snapshot(pre_restart),
            "recovered": _sanitized_snapshot(recovered),
        }
