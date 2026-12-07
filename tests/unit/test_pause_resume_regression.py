from __future__ import annotations

import logging
import unittest
from typing import Any

from miner_testcode.errors import DeviceError


class FakePauseResumeApi:
    def __init__(
        self,
        *,
        cold_boot_stuck: bool = False,
        fault_on_cold_boot_pause: bool = False,
    ) -> None:
        self.cold_boot_stuck = cold_boot_stuck
        self.fault_on_cold_boot_pause = fault_on_cold_boot_pause
        self.posts: list[str] = []
        self.in_cold_boot = False
        self.stuck_after_resume = False
        self.info: dict[str, Any] = {
            "version": "v2.15.2rc0-160-g08bed1bf",
            "boardVersion": "1004",
            "ASICModel": "BZM",
            "runningPartition": "ota_0",
            "uptimeSeconds": 90,
            "miningPaused": False,
            "hashRate": 950.0,
            "hashRate_1m": 940.0,
            "sharesAccepted": 2,
            "sharesRejected": 0,
            "poolDifficulty": 8192.0,
            "asicDifficulty": 256,
            "workReceived": 5,
            "coreVoltageActual": 2789.0,
            "totalHashes": 1000.0,
            "fanrpm": 1440,
            "hardware_fault": None,
            "asic_status": None,
            "hashrateMonitor": {
                "asics": [{"total": 240.0}, {"total": 235.0}, {"total": 240.0}, {"total": 235.0}]
            },
        }

    async def post_json(self, path: str, value: Any = None) -> bytes:
        self.posts.append(path)
        if path == "/api/system/pause":
            self.info["miningPaused"] = True
            self.info["hashRate"] = 0.0
            self.info["coreVoltageActual"] = 46.0
            self.info["fanrpm"] = 3780
            if self.in_cold_boot:
                if self.fault_on_cold_boot_pause:
                    self.info["hardware_fault"] = "BZM initialization failed"
                    self.info["asic_status"] = "BZM initialization failed"
                elif self.cold_boot_stuck:
                    self.stuck_after_resume = True
        elif path == "/api/system/resume":
            self.info["miningPaused"] = False
            self.info["coreVoltageActual"] = 2789.0
            if self.stuck_after_resume:
                # Reproduces PR #2043 @ f76846d5: rails re-energize, no tasks/work/hashrate.
                self.info["hashRate"] = 0.0
                self.info["workReceived"] = 0
                self.info["poolDifficulty"] = 0.0
                self.info["hashrateMonitor"] = {"asics": []}
            else:
                self.in_cold_boot = False
                self.info["hashRate"] = 960.0
                self.info["workReceived"] = int(self.info["workReceived"]) + 2
                self.info["poolDifficulty"] = 8192.0
                self.info["sharesAccepted"] = int(self.info["sharesAccepted"]) + 1
                self.info["totalHashes"] = float(self.info["totalHashes"]) + 100.0
                self.info["hashrateMonitor"] = {
                    "asics": [
                        {"total": 240.0},
                        {"total": 240.0},
                        {"total": 240.0},
                        {"total": 240.0},
                    ]
                }
        elif path == "/api/system/restart":
            self.in_cold_boot = True
            self.stuck_after_resume = False
            self.info["uptimeSeconds"] = 0
            self.info["miningPaused"] = False
            self.info["hashRate"] = 0.0
            self.info["workReceived"] = 0
            self.info["poolDifficulty"] = 0.0
            self.info["sharesAccepted"] = 0
            self.info["coreVoltageActual"] = 2789.0
            self.info["hashrateMonitor"] = {"asics": []}
        return b"{}"


class FakePauseResumeDevice:
    def __init__(
        self,
        api: FakePauseResumeApi,
        *,
        read_only: bool = False,
        auto_complete_boot_polls: int = 3,
    ) -> None:
        self.name = "fake-bonanza1004"
        self.api = api
        self.read_only = read_only
        self.auto_complete_boot_polls = auto_complete_boot_polls
        self._boot_polls = 0

    async def current_info(self) -> dict[str, Any]:
        if self.api.in_cold_boot and not self.api.info["miningPaused"] and not self.api.stuck_after_resume:
            self._boot_polls += 1
            if self._boot_polls > self.auto_complete_boot_polls:
                self.api.in_cold_boot = False
                self._boot_polls = 0
                self.api.info["uptimeSeconds"] = 35
                self.api.info["hashRate"] = 880.0
                self.api.info["workReceived"] = 2
                self.api.info["poolDifficulty"] = 8192.0
                self.api.info["sharesAccepted"] = 1
                self.api.info["totalHashes"] = float(self.api.info["totalHashes"]) + 50.0
                self.api.info["hashrateMonitor"] = {
                    "asics": [
                        {"total": 220.0},
                        {"total": 220.0},
                        {"total": 220.0},
                        {"total": 220.0},
                    ]
                }
        else:
            self._boot_polls = 0
            if not self.api.info["miningPaused"]:
                self.api.info["uptimeSeconds"] = int(self.api.info["uptimeSeconds"]) + 1
        return dict(self.api.info)


class PauseResumeRegressionUnitTest(unittest.IsolatedAsyncioTestCase):
    def _make_case(
        self,
        device: FakePauseResumeDevice,
        overrides: dict[str, Any] | None = None,
    ) -> Any:
        from tests.e2e.test_pause_resume_regression import PauseResumeRegressionTest

        case = PauseResumeRegressionTest("_class_fixture")
        case.device = device  # type: ignore[assignment]
        case.logger = logging.getLogger("test-pause-resume")
        case.chart = lambda *args, **kwargs: None  # type: ignore[method-assign]
        PauseResumeRegressionTest._evidence = {}
        settings = {
            "min_hashrate_ghs": 100,
            "pause_timeout": 2,
            "resume_timeout": 2,
            "cold_boot_window_seconds": 15,
            "pause_hold_seconds": 0.01,
            "require_accepted_share": True,
            "accepted_share_timeout": 2,
            "poll_interval": 0.01,
            "mining_poll_interval": 0.01,
            "restart_settle_seconds": 0.0,
            **(overrides or {}),
        }
        case.settings_for = lambda name: settings  # type: ignore[method-assign]
        return case

    async def test_all_three_lifecycle_cases_pass_on_fixed_firmware(self) -> None:
        api = FakePauseResumeApi()
        device = FakePauseResumeDevice(api)
        case = self._make_case(device)

        await case._case_01_normal_pause_and_resume()
        await case._case_02_cold_boot_pause_and_resume()
        await case._case_03_clean_restart_recovers_mining()

        self.assertIn("normal_pause_resume", case.__class__._evidence)
        self.assertIn("cold_boot_pause_resume", case.__class__._evidence)
        self.assertIn("clean_restart", case.__class__._evidence)
        self.assertEqual(
            api.posts,
            [
                "/api/system/pause",
                "/api/system/resume",
                "/api/system/pause",
                "/api/system/restart",
                "/api/system/pause",
                "/api/system/resume",
                "/api/system/pause",
                "/api/system/restart",
            ],
        )

    async def test_cold_boot_pause_fails_when_resume_leaves_miner_idle(self) -> None:
        api = FakePauseResumeApi(cold_boot_stuck=True)
        device = FakePauseResumeDevice(api)
        case = self._make_case(device, overrides={"resume_timeout": 0.15, "accepted_share_timeout": 0.15})

        with self.assertRaisesRegex(AssertionError, "cold-boot pause and resume"):
            await case._case_02_cold_boot_pause_and_resume()

    async def test_cold_boot_pause_fails_when_hardware_fault_is_latched(self) -> None:
        api = FakePauseResumeApi(fault_on_cold_boot_pause=True)
        device = FakePauseResumeDevice(api)
        case = self._make_case(device)

        with self.assertRaisesRegex(AssertionError, "hardware_fault"):
            await case._case_02_cold_boot_pause_and_resume()

    async def test_read_only_device_is_rejected_before_any_write(self) -> None:
        api = FakePauseResumeApi()
        device = FakePauseResumeDevice(api, read_only=True)
        case = self._make_case(device)

        with self.assertRaisesRegex(DeviceError, "read_only"):
            await case._case_01_normal_pause_and_resume()
        self.assertEqual(api.posts, [])


if __name__ == "__main__":
    unittest.main()
