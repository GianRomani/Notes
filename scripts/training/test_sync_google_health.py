#!/usr/bin/env python3
"""Stdlib unit tests for scripts/training/sync_google_health.py."""

from __future__ import annotations

import io
import json
import stat
import sys
import tempfile
import unittest
import urllib.parse
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sync_google_health as sgh  # noqa: E402


def _make_swim_point(
    point_id: str = "swim-12345678",
    start_time: str = "2026-11-21T07:00:00Z",
    end_time: str = "2026-11-21T07:45:00Z",
) -> dict[str, object]:
    return {
        "name": f"users/me/dataTypes/exercise/dataPoints/{point_id}",
        "exercise": {
            "interval": {
                "startTime": start_time,
                "startUtcOffset": "3600s",
                "endTime": end_time,
                "endUtcOffset": "3600s",
            },
            "exerciseType": "SWIMMING_POOL",
            "displayName": "Pool Swim",
            "exerciseMetadata": {"poolLengthMillimeters": "25000"},
            "metricsSummary": {
                "caloriesKcal": 480,
                "distanceMillimeters": 2000000,
                "averageHeartRateBeatsPerMinute": "144",
                "activeZoneMinutes": "41",
                "totalSwimLengths": 80,
                "averagePaceSecondsPerMeter": 1.15,
                "heartRateZoneDurations": {
                    "lightTime": "300s",
                    "moderateTime": "1200s",
                    "vigorousTime": "900s",
                    "peakTime": "0s",
                },
            },
        },
    }


def _make_run_point(point_id: str = "run-99999999") -> dict[str, object]:
    return {
        "name": f"users/me/dataTypes/exercise/dataPoints/{point_id}",
        "exercise": {
            "interval": {
                "startTime": "2026-11-21T17:00:00Z",
                "startUtcOffset": "3600s",
                "endTime": "2026-11-21T17:30:00Z",
                "endUtcOffset": "3600s",
            },
            "exerciseType": "RUNNING",
            "displayName": "Running",
            "metricsSummary": {
                "caloriesKcal": 320,
                "distanceMillimeters": 5000000,
                "averageHeartRateBeatsPerMinute": 152,
            },
        },
    }


class TestConfigAndSecurity(unittest.TestCase):
    def test_write_secure_json_sets_owner_only_permissions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_dir = Path(tmp) / "cfg"
            cfg_path = cfg_dir / "tokens.json"
            sgh._write_secure_json(cfg_path, {"access_token": "secret"})

            self.assertEqual(stat.S_IMODE(cfg_dir.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(cfg_path.stat().st_mode), 0o600)

    def test_load_config_reads_web_redirect_uris(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_dir = Path(tmp)
            (cfg_dir / "config.json").write_text(
                json.dumps(
                    {
                        "web": {
                            "client_id": "abc.apps.googleusercontent.com",
                            "client_secret": "sec-123",
                            "redirect_uris": ["http://127.0.0.1:9999/cb"],
                        }
                    }
                ),
                encoding="utf-8",
            )
            cfg = sgh.load_config(cfg_dir)
            self.assertEqual(cfg.redirect_uri, "http://127.0.0.1:9999/cb")

    def test_load_config_desktop_localhost_falls_back_to_default_port(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_dir = Path(tmp)
            (cfg_dir / "config.json").write_text(
                json.dumps(
                    {
                        "installed": {
                            "client_id": "abc.apps.googleusercontent.com",
                            "client_secret": "sec-123",
                            "redirect_uris": ["http://localhost"],
                        }
                    }
                ),
                encoding="utf-8",
            )
            cfg = sgh.load_config(cfg_dir)
            self.assertEqual(cfg.redirect_uri, sgh.DEFAULT_REDIRECT_URI)


class TestApiFilterAndParsing(unittest.TestCase):
    def test_fetch_uses_exercise_prefixed_aip160_filter_and_paginates(self) -> None:
        captured_urls: list[str] = []

        class FakeResponse:
            def __init__(self, body: dict[str, object]) -> None:
                self._body = json.dumps(body).encode("utf-8")

            def read(self) -> bytes:
                return self._body

            def __enter__(self) -> FakeResponse:
                return self

            def __exit__(self, *args: object) -> None:
                return None

        pages: list[dict[str, object]] = [
            {
                "dataPoints": [{"name": "users/me/dataTypes/exercise/dataPoints/1"}],
                "nextPageToken": "tok2",
            },
            {"dataPoints": [{"name": "users/me/dataTypes/exercise/dataPoints/2"}]},
        ]

        def fake_urlopen(req: object, timeout: int = 30) -> FakeResponse:
            captured_urls.append(req.full_url)  # type: ignore[attr-defined]
            return FakeResponse(pages.pop(0))

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            points = sgh.fetch_exercise_data_points("token", after_date="2026-11-01")

        self.assertEqual(len(points), 2)
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(captured_urls[0]).query)
        self.assertEqual(
            qs["filter"],
            ['exercise.interval.civil_start_time >= "2026-11-01T00:00:00"'],
        )
        qs2 = urllib.parse.parse_qs(urllib.parse.urlparse(captured_urls[1]).query)
        self.assertEqual(qs2["pageToken"], ["tok2"])

    def test_validate_iso_date_rejects_malformed(self) -> None:
        with self.assertRaises(ValueError):
            sgh._validate_iso_date("2026/11/01")

    def test_parse_and_render_swim_includes_rich_telemetry(self) -> None:
        workout = sgh.parse_data_point(_make_swim_point())
        self.assertIsNotNone(workout)
        assert workout is not None
        self.assertEqual(workout.discipline, "swim")
        self.assertEqual(workout.pool_length_m, 25.0)
        self.assertEqual(workout.total_swim_lengths, 80)
        self.assertEqual(workout.avg_pace_sec_per_m, 1.15)
        self.assertEqual(
            workout.hr_zone_minutes, {"Light": 5, "Moderate": 20, "Vigorous": 15}
        )

        md = sgh.render_workout_markdown(workout)
        self.assertIn("- **Pool Length:** 25 m", md)
        self.assertIn("- **Total Lengths:** 80", md)
        self.assertIn("- **Average Pace:** 1:55 / 100m", md)
        self.assertIn(
            "- **HR Zones:** Light 5 min | Moderate 20 min | Vigorous 15 min", md
        )
        self.assertIn("`swim-12345678`", md)

    def test_include_all_renders_other_discipline_with_generic_template(self) -> None:
        workout = sgh.parse_data_point(_make_run_point())
        self.assertIsNotNone(workout)
        assert workout is not None
        self.assertEqual(workout.discipline, "other")

        md = sgh.render_workout_markdown(workout)
        self.assertIn("#training/workout_log #note", md)
        self.assertNotIn("#training/gym_log", md)
        self.assertIn("- **Distance:** 5.00 km", md)

        with tempfile.TemporaryDirectory() as tmp:
            dest = sgh.target_log_path(Path(tmp), workout)
            self.assertEqual(dest.name, "2026-11-21 - Running.md")


class TestSyncAndCollisions(unittest.TestCase):
    def test_collision_never_overwrites_existing_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            logs_dir = Path(tmp)
            (logs_dir / "2026-11-21 - Swim.md").write_text("manual 1", encoding="utf-8")
            (logs_dir / "2026-11-21 - Swim 0800.md").write_text(
                "manual 2", encoding="utf-8"
            )
            workout = sgh.parse_data_point(_make_swim_point(point_id="abc99887766"))
            assert workout is not None

            dest = sgh.target_log_path(logs_dir, workout)
            self.assertEqual(dest.name, "2026-11-21 - Swim 0800-99887766.md")

    def test_dry_run_same_day_sessions_produce_distinct_paths_outside_repo(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg_dir = tmp_path / "cfg"
            logs_dir = tmp_path / "logs"
            sgh._write_secure_json(
                cfg_dir / "config.json",
                {"client_id": "id.apps.googleusercontent.com", "client_secret": "sec"},
            )
            points = [
                _make_swim_point(
                    "swim-am", "2026-11-21T07:00:00Z", "2026-11-21T07:45:00Z"
                ),
                _make_swim_point(
                    "swim-pm", "2026-11-21T16:00:00Z", "2026-11-21T16:45:00Z"
                ),
            ]

            buf = io.StringIO()
            with (
                mock.patch.object(sgh, "get_valid_access_token", return_value="tok"),
                mock.patch.object(
                    sgh, "fetch_exercise_data_points", return_value=points
                ),
                redirect_stdout(buf),
            ):
                rc = sgh.cmd_sync(
                    config_dir=cfg_dir,
                    logs_dir=logs_dir,
                    after_date="2026-11-01",
                    dry_run=True,
                    include_all=False,
                )

            self.assertEqual(rc, 0)
            output = buf.getvalue()
            self.assertIn("2026-11-21 - Swim.md", output)
            self.assertIn("2026-11-21 - Swim 1700.md", output)
            self.assertFalse(logs_dir.exists())

    def test_sync_idempotency_preserves_manual_edits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg_dir = tmp_path / "cfg"
            logs_dir = tmp_path / "logs"
            sgh._write_secure_json(
                cfg_dir / "config.json",
                {"client_id": "id.apps.googleusercontent.com", "client_secret": "sec"},
            )
            points = [_make_swim_point("swim-idem-1"), _make_run_point("run-idem-1")]

            with (
                mock.patch.object(sgh, "get_valid_access_token", return_value="tok"),
                mock.patch.object(
                    sgh, "fetch_exercise_data_points", return_value=points
                ),
                redirect_stdout(io.StringIO()),
            ):
                sgh.cmd_sync(
                    cfg_dir, logs_dir, "2026-11-01", dry_run=False, include_all=False
                )

            log_file = logs_dir / "2026-11-21 - Swim.md"
            self.assertTrue(log_file.exists())
            log_file.write_text(
                log_file.read_text(encoding="utf-8") + "\nManual note!\n",
                encoding="utf-8",
            )

            with (
                mock.patch.object(sgh, "get_valid_access_token", return_value="tok"),
                mock.patch.object(
                    sgh, "fetch_exercise_data_points", return_value=points
                ),
                redirect_stdout(io.StringIO()),
            ):
                sgh.cmd_sync(
                    cfg_dir, logs_dir, "2026-11-01", dry_run=False, include_all=False
                )

            self.assertIn("Manual note!", log_file.read_text(encoding="utf-8"))
            self.assertEqual(len(list(logs_dir.glob("*.md"))), 1)


if __name__ == "__main__":
    unittest.main()
