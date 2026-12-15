from __future__ import annotations

import unittest
from types import SimpleNamespace

from miner_testcode.testcase import MinerTestCase, validation_test


class ValidationTestSelectionTest(unittest.TestCase):
    def test_skips_unselected_pr_and_runs_selected_pr(self) -> None:
        class ValidationSelectionCase(MinerTestCase):
            @validation_test(1849, 1900)
            def test_related_prs(self) -> None:
                pass

        case = ValidationSelectionCase("test_related_prs")
        case._context = SimpleNamespace(validation_prs=frozenset())  # type: ignore[assignment]
        with self.assertRaisesRegex(unittest.SkipTest, "#1849, #1900"):
            case.setUp()

        case._context = SimpleNamespace(  # type: ignore[assignment]
            validation_prs=frozenset({1900})
        )
        case.setUp()

    def test_rejects_invalid_pr_declarations(self) -> None:
        with self.assertRaisesRegex(ValueError, "positive integer"):
            validation_test()
        with self.assertRaisesRegex(ValueError, "positive integer"):
            validation_test(0)

    def test_pr_1897_stratum_cases_remain_opt_in(self) -> None:
        from tests.e2e.test_stratum_v1_regression import StratumV1RegressionTest

        names = (
            "test_92_version_rolling_requires_accepted_configure",
            "test_93_zero_length_extranonce2_produces_work",
            "test_94_healthy_client_reconnects_reset_retry_history",
            "test_95_oversized_jobs_are_rejected_without_state_change",
            "test_96_burst_keeps_latest_clean_job_valid",
        )
        for name in names:
            with self.subTest(name=name):
                method = getattr(StratumV1RegressionTest, name)
                self.assertEqual(method.validation_prs, frozenset({1897}))


if __name__ == "__main__":
    unittest.main()


class StratumTimestampTest(unittest.TestCase):
    def make_case(self, allowance):
        from tests.e2e.test_stratum_v1_regression import StratumV1RegressionTest
        case = StratumV1RegressionTest("_class_fixture")
        case.settings_for = lambda name: {"max_ntime_roll_seconds": allowance}
        return case

    def test_timestamp_rolling_is_opt_in_and_bounded(self):
        self.make_case(0)._assert_submission_ntime("60000000", "60000000")
        with self.assertRaises(AssertionError):
            self.make_case(0)._assert_submission_ntime("60000001", "60000000")
        case = self.make_case(60)
        case._assert_submission_ntime("60000001", "60000000")
        case._assert_submission_ntime("6000003c", "60000000")
        for invalid in ("5fffffff", "6000003d", "6000000z", "600000000"):
            with self.subTest(invalid=invalid), self.assertRaises(AssertionError):
                case._assert_submission_ntime(invalid, "60000000")

    def test_invalid_rolling_bounds_fail_configuration(self):
        for invalid in (True, -1, 121, "60", 1.5):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.make_case(invalid)._max_ntime_roll_seconds()


class OversizedNotificationTest(unittest.IsolatedAsyncioTestCase):
    async def test_malformed_id_reaches_wire_without_relaxing_valid_job_bounds(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from miner_testcode.interfaces.fake_stratum import FakeStratumV1Server
        from tests.e2e.test_stratum_v1_regression import StratumV1RegressionTest

        case = StratumV1RegressionTest("_class_fixture")
        case.device = SimpleNamespace(current_info=AsyncMock(return_value={"workReceived": 1}))
        case.logger = SimpleNamespace(info=lambda *args: None)
        case._processing_barrier = AsyncMock()
        case._mine_one_share = AsyncMock()
        server = AsyncMock(spec=FakeStratumV1Server)
        server.requests = []
        server.extranonce1 = "01020304050607"
        server.extranonce2_size = 8
        await case._case_95_oversized_jobs_are_rejected_without_state_change(
            server, SimpleNamespace(connection_id=7), {})
        self.assertEqual(server.send_json.await_count, 3)
        first = server.send_json.await_args_list[0]
        self.assertEqual(first.args[0]["method"], "mining.notify")
        self.assertEqual(first.args[0]["params"][0], "j" * 512)
        self.assertEqual(first.kwargs["session"], 7)
        self.assertEqual(case._mine_one_share.await_count, 4)
        final_job = case._mine_one_share.await_args.args[1]
        self.assertEqual(final_job.job_id, "large-valid-suffix")


class RepeatedJobTest(unittest.IsolatedAsyncioTestCase):
    """Run the hardware case against simulated miners on loopback."""

    async def run_case(self, *, restart, roll=0, units=6):
        import asyncio
        import json
        from miner_testcode.interfaces.fake_stratum import FakeStratumV1Server
        from tests.e2e.test_stratum_v1_regression import StratumV1RegressionTest

        async def miner(reader, writer):
            def send(message):
                writer.write(json.dumps(message).encode() + b"\n")

            send({"id": 1, "method": "mining.subscribe", "params": ["simulated"]})
            send({"id": 2, "method": "mining.authorize", "params": ["worker", "x"]})
            extranonce2 = 0
            while line := await reader.readline():
                message = json.loads(line)
                if message.get("method") == "mining.ping":
                    send({"id": message["id"], "method": "pong", "params": []})
                elif message.get("method") == "mining.notify":
                    job_id, ntime = message["params"][0], int(message["params"][7], 16)
                    if restart:
                        extranonce2 = 0
                    for _ in range(units):
                        for offset in range(roll + 1):
                            send({"id": 3, "method": "mining.submit", "params": [
                                "worker", job_id, f"{extranonce2:016x}",
                                f"{ntime + offset:08x}", f"{extranonce2 * 7919:08x}",
                                "00002000"]})
                        extranonce2 += 1

        case = StratumV1RegressionTest("_class_fixture")
        case.settings_for = lambda name: {"max_ntime_roll_seconds": roll}
        case.logger = SimpleNamespace(info=lambda *args: None)
        async with FakeStratumV1Server() as server:
            reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
            client = asyncio.create_task(miner(reader, writer))
            try:
                handshake = await server.wait_for_handshake(timeout=2)
                return await case._case_06_repeated_job_gets_new_work(
                    server, handshake, {}, 0.05)
            finally:
                client.cancel()
                await asyncio.gather(client, return_exceptions=True)
                writer.close()

    async def test_continuing_extranonce2_passes(self):
        self.assertEqual(await self.run_case(restart=False), [])
        self.assertEqual(await self.run_case(restart=False, roll=3), [])

    async def test_restarting_extranonce2_fails_for_an_identical_job(self):
        self.assertEqual(await self.run_case(restart=True), [
            "again-ntime+0: 6 of 6 shares were already submitted for first-ntime+0"])

    async def test_timestamp_rolling_also_fails_for_a_slightly_later_job(self):
        self.assertEqual(await self.run_case(restart=True, roll=3), [
            "again-ntime+0: 24 of 24 shares were already submitted for first-ntime+0",
            "again-ntime+2: 12 of 24 shares were already submitted for first-ntime+2"])

    async def test_too_few_shares_cannot_pass(self):
        with self.assertRaisesRegex(AssertionError, "too few shares"):
            await self.run_case(restart=False, units=4)

    def test_check_is_opt_in_and_bounded(self):
        from tests.e2e.test_stratum_v1_regression import StratumV1RegressionTest
        case = StratumV1RegressionTest("_class_fixture")
        case.settings_for = lambda name: {}
        self.assertEqual(case._repeated_job_seconds(), 0)
        with self.assertRaisesRegex(unittest.SkipTest, "repeated_job_seconds"):
            case.test_06_repeated_job_gets_new_work()
        for invalid in (True, -1, 121, "30", 1.5):
            case.settings_for = lambda name: {"repeated_job_seconds": invalid}
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                case._repeated_job_seconds()

    def test_repeated_work_does_not_skip_later_cases(self):
        from unittest.mock import AsyncMock, patch
        import asyncio
        from tests.e2e.test_stratum_v1_regression import StratumV1RegressionTest
        case = StratumV1RegressionTest("_class_fixture")
        case.settings_for = lambda name: {"repeated_job_seconds": 30}
        case._case_06_repeated_job_gets_new_work = AsyncMock(return_value=["repeated"])
        with asyncio.Runner() as runner, patch.multiple(
            StratumV1RegressionTest, create=True, _class_runner=runner, _server=None,
            _handshake=None, _settings={}, _ordered_case_failed=False,
        ):
            with self.assertRaisesRegex(AssertionError, "same headers twice"):
                case.test_06_repeated_job_gets_new_work()
            self.assertFalse(StratumV1RegressionTest._ordered_case_failed)
