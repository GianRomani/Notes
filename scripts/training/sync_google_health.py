#!/usr/bin/env python3
"""Sync swimming and gym workouts from Google Health API v4 (Pixel Watch 2) to Obsidian logs.

Zero-dependency Python 3.12+ CLI using Google OAuth 2.0 Authorization Code Flow with PKCE.
Credentials and tokens are stored outside this public repository in:
    ~/.config/google-health-sync/config.json
    ~/.config/google-health-sync/tokens.json
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.server
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_HEALTH_BASE_URL = "https://health.googleapis.com/v4/users/me/dataTypes"
GOOGLE_HEALTH_EXERCISE_URL = f"{GOOGLE_HEALTH_BASE_URL}/exercise/dataPoints"
GOOGLE_HEALTH_HR_ROLLUP_URL = f"{GOOGLE_HEALTH_BASE_URL}/heart-rate/dataPoints:rollUp"
GOOGLE_HEALTH_RHR_URL = f"{GOOGLE_HEALTH_BASE_URL}/daily-resting-heart-rate/dataPoints"
GOOGLE_HEALTH_HRV_URL = (
    f"{GOOGLE_HEALTH_BASE_URL}/daily-heart-rate-variability/dataPoints"
)
GOOGLE_HEALTH_SLEEP_URL = f"{GOOGLE_HEALTH_BASE_URL}/sleep/dataPoints"

DEFAULT_CONFIG_DIR = Path.home() / ".config" / "google-health-sync"
DEFAULT_REDIRECT_URI = "http://127.0.0.1:8765/callback"
OAUTH_CALLBACK_TIMEOUT_SEC = 180
DEFAULT_SCOPES = (
    "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly",
    "https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly",
    "https://www.googleapis.com/auth/googlehealth.sleep.readonly",
)
DEFAULT_SCOPE = " ".join(DEFAULT_SCOPES)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LOGS_DIR = REPO_ROOT / "Training" / "Logs"
DEFAULT_READINESS_PATH = REPO_ROOT / ".notes" / "training" / "readiness.json"

SWIM_KEYWORDS = ("swim",)
GYM_KEYWORDS = (
    "weight",
    "strength",
    "workout",
    "gym",
    "circuit",
    "core",
    "functional",
    "bootcamp",
    "crossfit",
    "calisthenics",
    "lifting",
)


@dataclass(frozen=True)
class GoogleHealthConfig:
    """Google Cloud OAuth 2.0 client configuration loaded from outside the repo."""

    client_id: str
    client_secret: str
    redirect_uri: str = DEFAULT_REDIRECT_URI


@dataclass(frozen=True)
class WorkoutActivity:
    """Normalized workout record extracted from Google Health API v4 exercise dataPoints."""

    data_point_id: str
    discipline: str  # "swim" | "gym" | "other"
    activity_name: str
    exercise_type: str
    start_time: datetime
    duration_min: float
    distance_m: float | None
    avg_hr: int | None
    calories: int | None
    active_zone_minutes: int | None
    max_hr: int | None = None
    start_time_utc: str | None = None
    end_time_utc: str | None = None
    pool_length_m: float | None = None
    total_swim_lengths: int | None = None
    avg_pace_sec_per_m: float | None = None
    hr_zone_minutes: dict[str, int] | None = None


def _write_secure_json(path: Path, payload: dict[str, Any]) -> None:
    """Write JSON to disk with owner-only permissions (0600) without a TOCTOU window."""
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    serialized = json.dumps(payload, indent=2) + "\n"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(serialized)
    os.chmod(path, 0o600)


def _extract_redirect_uri(data: dict[str, Any]) -> str:
    """Extract redirect URI from flat config or Google Cloud downloaded OAuth JSON."""
    single = str(data.get("redirect_uri", "")).strip()
    if single:
        return single

    raw_uris = data.get("redirect_uris")
    if isinstance(raw_uris, list):
        candidates = [str(uri).strip() for uri in raw_uris if str(uri).strip()]
        for uri in candidates:
            parsed = urllib.parse.urlparse(uri)
            if parsed.hostname in ("127.0.0.1", "localhost") and parsed.port:
                return uri
        for uri in candidates:
            parsed = urllib.parse.urlparse(uri)
            if parsed.hostname not in ("127.0.0.1", "localhost"):
                return uri

    return DEFAULT_REDIRECT_URI


def load_config(config_dir: Path) -> GoogleHealthConfig:
    """Load OAuth client config from ~/.config/google-health-sync/config.json.

    Supports either a flat JSON object (`client_id`, `client_secret`) or a raw
    Google Cloud Console downloaded OAuth JSON (`installed` or `web` key).
    """
    config_path = config_dir / "config.json"
    if not config_path.exists():
        raise FileNotFoundError(
            f"Config file not found at {config_path}. "
            "Run `python3 scripts/training/sync_google_health.py init` first."
        )

    raw = json.loads(config_path.read_text(encoding="utf-8"))
    data = raw.get("installed") or raw.get("web") or raw
    client_id = str(data.get("client_id", "")).strip()
    client_secret = str(data.get("client_secret", "")).strip()
    redirect_uri = _extract_redirect_uri(data)

    if not client_id or not client_secret or "YOUR_" in client_id:
        raise ValueError(
            f"Please fill in `client_id` and `client_secret` in {config_path}."
        )
    return GoogleHealthConfig(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
    )


def _post_token(form_data: dict[str, str]) -> dict[str, Any]:
    encoded = urllib.parse.urlencode(form_data).encode("utf-8")
    request = urllib.request.Request(
        GOOGLE_TOKEN_URL,
        data=encoded,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload: dict[str, Any] = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"Google OAuth token request failed ({exc.code}): {body}"
        ) from exc

    expires_in = int(payload.get("expires_in", 3600))
    payload["expires_at"] = int(time.time()) + expires_in - 60
    return payload


def _generate_pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def cmd_init(config_dir: Path) -> int:
    """Create a starter config.json outside the repository."""
    config_path = config_dir / "config.json"
    if config_path.exists():
        print(f"Config already exists at {config_path}")
        return 0

    starter = {
        "client_id": "YOUR_GOOGLE_CLOUD_CLIENT_ID.apps.googleusercontent.com",
        "client_secret": "YOUR_GOOGLE_CLOUD_CLIENT_SECRET",
        "redirect_uri": DEFAULT_REDIRECT_URI,
    }
    _write_secure_json(config_path, starter)
    print(f"Created {config_path} (permissions 0600).")
    print(
        "Paste your Google Cloud OAuth credentials (or copy your downloaded "
        "client_secret JSON to this path), then run `auth`."
    )
    return 0


def cmd_auth(config_dir: Path) -> int:
    """Run local Google OAuth 2.0 Authorization Code + PKCE flow and save tokens."""
    config = load_config(config_dir)
    parsed_redirect = urllib.parse.urlparse(config.redirect_uri)
    host = parsed_redirect.hostname or "127.0.0.1"
    port = parsed_redirect.port or 8765
    expected_path = parsed_redirect.path or "/callback"

    verifier, challenge = _generate_pkce_pair()
    state = secrets.token_urlsafe(24)

    auth_params = {
        "response_type": "code",
        "client_id": config.client_id,
        "redirect_uri": config.redirect_uri,
        "scope": DEFAULT_SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state,
    }
    auth_url = f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(auth_params)}"

    received: dict[str, str] = {}

    class CallbackHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            req_url = urllib.parse.urlparse(self.path)
            if req_url.path != expected_path:
                self.send_response(404)
                self.end_headers()
                return

            qs = urllib.parse.parse_qs(req_url.query)
            if "error" in qs:
                received["error"] = qs["error"][0]
            elif "code" in qs:
                received["code"] = qs["code"][0]
                received["state"] = qs.get("state", [""])[0]
            else:
                self.send_response(400)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"Missing OAuth code or error parameter.")
                return

            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(
                b"<html><body><h2>Google Health authorization received.</h2>"
                b"<p>You can close this tab and return to your terminal.</p>"
                b"</body></html>"
            )

        def log_message(self, format: str, *args: object) -> None:
            return

    server = http.server.HTTPServer((host, port), CallbackHandler)
    server.timeout = 1.0
    print("Opening browser for Google Health API authorization...")
    print(f"If it does not open automatically, visit:\n{auth_url}\n")
    webbrowser.open(auth_url)

    deadline = time.monotonic() + OAUTH_CALLBACK_TIMEOUT_SEC
    try:
        while not received:
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"Timed out after {OAUTH_CALLBACK_TIMEOUT_SEC}s waiting for "
                    "Google OAuth callback."
                )
            server.handle_request()
    finally:
        server.server_close()

    if "error" in received:
        raise RuntimeError(f"Google authorization failed: {received['error']}")
    if not secrets.compare_digest(received.get("state", ""), state):
        raise RuntimeError("OAuth state mismatch; aborting authorization.")

    tokens = _post_token(
        {
            "client_id": config.client_id,
            "client_secret": config.client_secret,
            "grant_type": "authorization_code",
            "redirect_uri": config.redirect_uri,
            "code": received["code"],
            "code_verifier": verifier,
        }
    )
    tokens_path = config_dir / "tokens.json"
    _write_secure_json(tokens_path, tokens)
    print(f"Authentication successful! Tokens saved to {tokens_path} (0600).")
    return 0


def get_valid_access_token(config_dir: Path, config: GoogleHealthConfig) -> str:
    """Return a valid Google OAuth access token, refreshing it if expired."""
    tokens_path = config_dir / "tokens.json"
    if not tokens_path.exists():
        raise FileNotFoundError(
            f"Tokens not found at {tokens_path}. "
            "Run `python3 scripts/training/sync_google_health.py auth` first."
        )

    tokens: dict[str, Any] = json.loads(tokens_path.read_text(encoding="utf-8"))
    if int(tokens.get("expires_at", 0)) > int(time.time()):
        return str(tokens["access_token"])

    refresh_token = str(tokens.get("refresh_token", "")).strip()
    if not refresh_token:
        raise RuntimeError(
            "Missing refresh_token; re-run `python3 scripts/training/sync_google_health.py auth`."
        )

    refreshed = _post_token(
        {
            "client_id": config.client_id,
            "client_secret": config.client_secret,
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        }
    )
    if "refresh_token" not in refreshed:
        refreshed["refresh_token"] = refresh_token
    _write_secure_json(tokens_path, refreshed)
    return str(refreshed["access_token"])


def _validate_iso_date(date_str: str) -> str:
    """Validate YYYY-MM-DD date string and return canonical ISO format."""
    try:
        return date.fromisoformat(date_str.strip()).isoformat()
    except ValueError as exc:
        raise ValueError(
            f"Invalid date '{date_str}'. Expected YYYY-MM-DD format."
        ) from exc


def _fetch_paginated_data_points(
    access_token: str,
    base_url: str,
    filter_expr: str,
    page_size: int = 100,
    allow_missing_scope: bool = False,
) -> list[dict[str, Any]]:
    """Fetch paginated Google Health API v4 dataPoints for a given endpoint."""
    all_points: list[dict[str, Any]] = []
    page_token: str | None = None

    while True:
        params: dict[str, str] = {
            "pageSize": str(page_size),
            "filter": filter_expr,
        }
        if page_token:
            params["pageToken"] = page_token

        url = f"{base_url}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(
            url,
            headers={"Authorization": f"Bearer {access_token}"},
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                payload: dict[str, Any] = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            if allow_missing_scope and exc.code == 403:
                return []
            raise RuntimeError(
                f"Google Health API request failed ({exc.code}): {body}"
            ) from exc

        all_points.extend(payload.get("dataPoints", []))
        next_token = payload.get("nextPageToken")
        if not next_token:
            break
        page_token = str(next_token)

    return all_points


def fetch_exercise_data_points(
    access_token: str,
    after_date: str,
    page_size: int = 100,
) -> list[dict[str, Any]]:
    """Fetch exercise dataPoints from Google Health API v4 with pagination."""
    validated_date = _validate_iso_date(after_date)
    filter_expr = f'exercise.interval.civil_start_time >= "{validated_date}T00:00:00"'
    return _fetch_paginated_data_points(
        access_token=access_token,
        base_url=GOOGLE_HEALTH_EXERCISE_URL,
        filter_expr=filter_expr,
        page_size=page_size,
    )


def fetch_workout_max_hr(
    access_token: str,
    start_time_utc: str | None,
    end_time_utc: str | None,
) -> int | None:
    """Fetch Max HR for a workout interval via heart-rate:rollUp (graceful on 403)."""
    if not start_time_utc or not end_time_utc:
        return None
    try:
        start_dt = datetime.fromisoformat(start_time_utc.replace("Z", "+00:00"))
        end_dt = datetime.fromisoformat(end_time_utc.replace("Z", "+00:00"))
    except ValueError:
        return None
    span_sec = int(max(60.0, (end_dt - start_dt).total_seconds() + 60.0))
    body = json.dumps(
        {
            "range": {"startTime": start_time_utc, "endTime": end_time_utc},
            "windowSize": f"{span_sec}s",
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        GOOGLE_HEALTH_HR_ROLLUP_URL,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload: dict[str, Any] = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 403:
            return None
        body_err = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"Google Health HR rollUp failed ({exc.code}): {body_err}"
        ) from exc

    max_values: list[int] = []
    for point in payload.get("rollupDataPoints", []):
        hr = point.get("heartRate") or {}
        val = _to_optional_int(hr.get("beatsPerMinuteMax"))
        if val is not None and val > 0:
            max_values.append(val)
    return max(max_values) if max_values else None


def _parse_protobuf_seconds(duration_str: Any) -> float | None:
    """Parse protobuf Duration strings such as '1800s' or '-3600.5s' into seconds."""
    if duration_str is None:
        return None
    text = str(duration_str).strip()
    if not text:
        return None
    if text.endswith("s"):
        text = text[:-1]
    try:
        return float(text)
    except ValueError:
        return None


def _parse_local_datetime(timestamp_str: str, utc_offset_str: Any) -> datetime:
    """Parse RFC 3339 timestamp and apply optional protobuf startUtcOffset."""
    dt = datetime.fromisoformat(timestamp_str.replace("Z", "+00:00"))
    offset_sec = _parse_protobuf_seconds(utc_offset_str)
    if offset_sec is not None:
        tz = timezone(timedelta(seconds=offset_sec))
        return dt.astimezone(tz)
    return dt


def classify_discipline(exercise_type: str, display_name: str) -> str:
    """Map Google Health exerciseType / displayName to 'swim', 'gym', or 'other'."""
    combined = f"{exercise_type} {display_name}".lower()
    if any(keyword in combined for keyword in SWIM_KEYWORDS):
        return "swim"
    if any(keyword in combined for keyword in GYM_KEYWORDS):
        return "gym"
    return "other"


def _to_optional_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def _to_optional_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_hr_zone_minutes(raw_zones: Any) -> dict[str, int] | None:
    """Convert heartRateZoneDurations protobuf strings into rounded minutes."""
    if not isinstance(raw_zones, dict):
        return None
    zone_map = (
        ("lightTime", "Light"),
        ("moderateTime", "Moderate"),
        ("vigorousTime", "Vigorous"),
        ("peakTime", "Peak"),
    )
    parsed: dict[str, int] = {}
    for key, label in zone_map:
        secs = _parse_protobuf_seconds(raw_zones.get(key))
        if secs is not None and secs > 0:
            mins = int(round(secs / 60.0))
            if mins > 0:
                parsed[label] = mins
    return parsed or None


def parse_data_point(raw: dict[str, Any]) -> WorkoutActivity | None:
    """Convert a raw Google Health v4 exercise dataPoint into a WorkoutActivity."""
    resource_name = str(raw.get("name", "")).strip()
    data_point_id = resource_name.rsplit("/", 1)[-1] if resource_name else ""
    exercise = raw.get("exercise")
    if not data_point_id or not isinstance(exercise, dict):
        return None

    interval = exercise.get("interval", {})
    start_raw = str(interval.get("startTime", "")).strip()
    if not start_raw:
        return None

    start_time = _parse_local_datetime(start_raw, interval.get("startUtcOffset"))
    duration_sec = _parse_protobuf_seconds(exercise.get("activeDuration"))
    if duration_sec is None and interval.get("endTime"):
        end_time = _parse_local_datetime(
            str(interval["endTime"]), interval.get("endUtcOffset")
        )
        duration_sec = max(0.0, (end_time - start_time).total_seconds())
    duration_min = round((duration_sec or 0.0) / 60.0, 1)

    exercise_type = str(exercise.get("exerciseType", "")).strip()
    display_name = (
        str(exercise.get("displayName", "")).strip()
        or exercise_type.replace("_", " ").title()
        or "Workout"
    )

    metrics = exercise.get("metricsSummary") or {}
    metadata = exercise.get("exerciseMetadata") or {}
    dist_mm = _to_optional_float(metrics.get("distanceMillimeters"))
    distance_m = dist_mm / 1000.0 if dist_mm is not None and dist_mm > 0 else None

    raw_pool_mm = (
        metadata.get("poolLengthMillimeters")
        if isinstance(metadata, dict)
        and metadata.get("poolLengthMillimeters") is not None
        else exercise.get("poolLengthMillimeters")
        if exercise.get("poolLengthMillimeters") is not None
        else metrics.get("poolLengthMillimeters")
    )
    pool_mm = _to_optional_float(raw_pool_mm)
    pool_length_m = pool_mm / 1000.0 if pool_mm is not None and pool_mm > 0 else None

    avg_pace = _to_optional_float(metrics.get("averagePaceSecondsPerMeter"))
    avg_pace_sec_per_m = avg_pace if avg_pace is not None and avg_pace > 0 else None

    return WorkoutActivity(
        data_point_id=data_point_id,
        discipline=classify_discipline(exercise_type, display_name),
        activity_name=display_name,
        exercise_type=exercise_type,
        start_time=start_time,
        duration_min=duration_min,
        distance_m=distance_m,
        avg_hr=_to_optional_int(metrics.get("averageHeartRateBeatsPerMinute")),
        calories=_to_optional_int(metrics.get("caloriesKcal")),
        active_zone_minutes=_to_optional_int(metrics.get("activeZoneMinutes")),
        start_time_utc=start_raw,
        end_time_utc=str(interval.get("endTime", "")).strip() or None,
        pool_length_m=pool_length_m,
        total_swim_lengths=_to_optional_int(metrics.get("totalSwimLengths")),
        avg_pace_sec_per_m=avg_pace_sec_per_m,
        hr_zone_minutes=_parse_hr_zone_minutes(metrics.get("heartRateZoneDurations")),
    )


def _format_swim_pace(
    distance_m: float | None,
    duration_min: float,
    avg_pace_sec_per_m: float | None = None,
) -> str:
    if avg_pace_sec_per_m is not None and avg_pace_sec_per_m > 0:
        seconds_per_100m = avg_pace_sec_per_m * 100.0
    elif distance_m and distance_m > 0 and duration_min > 0:
        seconds_per_100m = (duration_min * 60.0) / (distance_m / 100.0)
    else:
        return "__:__ / 100m"
    mins = int(seconds_per_100m // 60)
    secs = int(round(seconds_per_100m % 60))
    if secs == 60:
        mins += 1
        secs = 0
    return f"{mins}:{secs:02d} / 100m"


def _format_hr_zones_line(hr_zone_minutes: dict[str, int] | None) -> str:
    if not hr_zone_minutes:
        return ""
    parts = [f"{label} {mins} min" for label, mins in hr_zone_minutes.items()]
    return f"- **HR Zones:** {' | '.join(parts)}\n"


def render_workout_markdown(workout: WorkoutActivity) -> str:
    """Render a vault-compliant Obsidian markdown log (no YAML frontmatter)."""
    created_str = workout.start_time.strftime("%Y-%m-%d %H:%M")
    date_str = workout.start_time.strftime("%Y-%m-%d")
    avg_hr_part = (
        f"Avg {workout.avg_hr} bpm" if workout.avg_hr is not None else "Avg __ bpm"
    )
    max_hr_part = (
        f"Max {workout.max_hr} bpm" if workout.max_hr is not None else "Max __ bpm"
    )
    hr_str = f"{avg_hr_part} | {max_hr_part}"
    cal_str = f"{workout.calories} kcal" if workout.calories is not None else "__ kcal"
    azm_line = (
        f"- **Active Zone Minutes:** {workout.active_zone_minutes}\n"
        if workout.active_zone_minutes is not None
        else ""
    )
    hr_zones_line = _format_hr_zones_line(workout.hr_zone_minutes)

    if workout.discipline == "swim":
        pool_str = (
            f"{workout.pool_length_m:g} m"
            if workout.pool_length_m is not None
            else "(25m / 50m)"
        )
        dist_str = (
            f"{int(round(workout.distance_m))} m"
            if workout.distance_m is not None
            else "__ m"
        )
        lengths_line = (
            f"- **Total Lengths:** {workout.total_swim_lengths}\n"
            if workout.total_swim_lengths is not None
            else ""
        )
        pace_str = _format_swim_pace(
            workout.distance_m, workout.duration_min, workout.avg_pace_sec_per_m
        )
        return (
            f"Created: {created_str}\n"
            "#training/swim_log #note\n\n"
            f"**{date_str} — {workout.activity_name}** — Imported from Pixel Watch 2 / Google Health.\n\n"
            "## Session Overview\n\n"
            f"- **Date:** {date_str}\n"
            "- **Session Type:** (Zurileu Team / Weekend Long / Solo)\n"
            f"- **Pool Length:** {pool_str}\n"
            f"- **Total Distance:** {dist_str}\n"
            f"{lengths_line}"
            f"- **Duration:** {workout.duration_min:g} min\n"
            f"- **Average Pace:** {pace_str}\n"
            f"- **Heart Rate (Pixel Watch 2 / Google Health):** {hr_str}\n"
            f"{hr_zones_line}"
            f"- **Calories:** {cal_str}\n"
            f"{azm_line}"
            "- **RPE (1–10):**\n"
            "- **Data Source:** Google Health API v4\n"
            f"- **Google Health ID:** `{workout.data_point_id}`\n\n"
            "---\n\n"
            "## Workout Breakdown\n\n"
            "- **Warm-Up:**\n"
            "- **Pre-Set / Drills:**\n"
            "- **Main Set:**\n"
            "- **Cool-Down:**\n\n"
            "---\n\n"
            "## Technique, Body & Recovery Notes\n\n"
            "- **Technique Cues / Focus:**\n"
            "- **Shoulders & Joint Feel:** (Fresh / Tight / Sore)\n"
            "- **Energy & Pacing Notes:**\n"
            "- **Next Session Adjustments:**\n\n"
            "---\n\n"
            "## See Also\n\n"
            "- [[Training Dashboard]]\n"
            "- [[Training/Logs/Training Data and Logs Overview|Training Data and Logs Overview]]\n"
            "- [[Training/Swimming/Workouts/Weekend Swim Workouts|Weekend Swim Workouts]]\n\n"
            "#### Tags\n"
            "#training #swimming #swim_log\n"
        )

    if workout.discipline == "gym":
        return (
            f"Created: {created_str}\n"
            "#training/gym_log #note\n\n"
            f"**{date_str} — {workout.activity_name}** — Imported from Pixel Watch 2 / Google Health.\n\n"
            "## Session Overview\n\n"
            f"- **Date:** {date_str}\n"
            "- **Program / Split:** (Full Body A / Full Body B / Custom)\n"
            f"- **Duration:** {workout.duration_min:g} min\n"
            f"- **Heart Rate (Pixel Watch 2 / Google Health):** {hr_str}\n"
            f"{hr_zones_line}"
            f"- **Calories:** {cal_str}\n"
            f"{azm_line}"
            "- **RPE (1–10):**\n"
            "- **Pre-Session Mobility Completed:** (Yes / Partial / No)\n"
            "- **Data Source:** Google Health API v4\n"
            f"- **Google Health ID:** `{workout.data_point_id}`\n\n"
            "---\n\n"
            "## Exercise Log\n\n"
            "| Exercise | Sets x Reps | Load (kg) | RIR | Notes |\n"
            "| :--- | :--- | :--- | :---: | :--- |\n"
            "| | | | | |\n\n"
            "---\n\n"
            "## Joint Health & Progression Notes\n\n"
            "- **Shoulders / Back / Knees Check:** (Pain-free / Tight / Sore)\n"
            "- **Fatigue Impact on Upcoming Swim:** (Low / Moderate / High)\n"
            "- **Next Session Progression:**\n\n"
            "---\n\n"
            "## See Also\n\n"
            "- [[Training Dashboard]]\n"
            "- [[Training/Logs/Training Data and Logs Overview|Training Data and Logs Overview]]\n"
            "- [[Training/Gym/Programs/Two-Day Gym Program|Two-Day Gym Program]]\n\n"
            "#### Tags\n"
            "#training #gym #gym_log #strength_training\n"
        )

    dist_line = (
        f"- **Distance:** {workout.distance_m / 1000.0:.2f} km\n"
        if workout.distance_m is not None
        else ""
    )
    return (
        f"Created: {created_str}\n"
        "#training/workout_log #note\n\n"
        f"**{date_str} — {workout.activity_name}** — Imported from Pixel Watch 2 / Google Health.\n\n"
        "## Session Overview\n\n"
        f"- **Date:** {date_str}\n"
        f"- **Activity:** {workout.activity_name}\n"
        f"{dist_line}"
        f"- **Duration:** {workout.duration_min:g} min\n"
        f"- **Heart Rate (Pixel Watch 2 / Google Health):** {hr_str}\n"
        f"{hr_zones_line}"
        f"- **Calories:** {cal_str}\n"
        f"{azm_line}"
        "- **RPE (1–10):**\n"
        "- **Data Source:** Google Health API v4\n"
        f"- **Google Health ID:** `{workout.data_point_id}`\n\n"
        "---\n\n"
        "## Notes\n\n"
        "- **Session Notes:**\n"
        "- **Body & Recovery Feel:**\n\n"
        "---\n\n"
        "## See Also\n\n"
        "- [[Training Dashboard]]\n"
        "- [[Training/Logs/Training Data and Logs Overview|Training Data and Logs Overview]]\n\n"
        "#### Tags\n"
        "#training #workout_log\n"
    )


def find_existing_ids(logs_dir: Path) -> set[str]:
    """Scan Training/Logs/*.md for previously imported Google Health IDs."""
    ids: set[str] = set()
    if not logs_dir.exists():
        return ids
    pattern = re.compile(r"Google Health ID:\*\*\s*`?([^\s`]+)`?")
    for md_file in logs_dir.glob("*.md"):
        text = md_file.read_text(encoding="utf-8", errors="ignore")
        for match in pattern.finditer(text):
            ids.add(match.group(1))
    return ids


def _sanitize_filename_label(text: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', " ", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned or "Workout"


def target_log_path(
    logs_dir: Path,
    workout: WorkoutActivity,
    planned_paths: set[Path] | None = None,
) -> Path:
    """Compute a collision-free filename in Training/Logs/ without overwriting."""
    taken = planned_paths if planned_paths is not None else set()
    date_str = workout.start_time.strftime("%Y-%m-%d")
    if workout.discipline == "swim":
        label = "Swim"
    elif workout.discipline == "gym":
        label = "Gym"
    else:
        label = _sanitize_filename_label(workout.activity_name)

    def _is_available(candidate: Path) -> bool:
        return not candidate.exists() and candidate not in taken

    base = logs_dir / f"{date_str} - {label}.md"
    if _is_available(base):
        return base

    time_suffix = workout.start_time.strftime("%H%M")
    timed = logs_dir / f"{date_str} - {label} {time_suffix}.md"
    if _is_available(timed):
        return timed

    short_id = re.sub(r"[^A-Za-z0-9_-]+", "", workout.data_point_id)[-8:] or "dup"
    with_id = logs_dir / f"{date_str} - {label} {time_suffix}-{short_id}.md"
    if _is_available(with_id):
        return with_id

    counter = 2
    while True:
        numbered = (
            logs_dir / f"{date_str} - {label} {time_suffix}-{short_id}-{counter}.md"
        )
        if _is_available(numbered):
            return numbered
        counter += 1


def _display_path(path: Path) -> str:
    resolved = path.resolve()
    if resolved.is_relative_to(REPO_ROOT):
        return str(resolved.relative_to(REPO_ROOT))
    return str(path)


def cmd_sync(
    config_dir: Path,
    logs_dir: Path,
    after_date: str,
    dry_run: bool,
    include_all: bool,
) -> int:
    """Fetch Google Health workouts and write new Obsidian markdown logs."""
    validated_after = _validate_iso_date(after_date)
    config = load_config(config_dir)
    access_token = get_valid_access_token(config_dir, config)
    raw_points = fetch_exercise_data_points(access_token, after_date=validated_after)

    existing_ids = find_existing_ids(logs_dir)
    planned_paths: set[Path] = set()
    created_count = 0
    skipped_existing = 0
    skipped_other = 0

    for raw in raw_points:
        workout = parse_data_point(raw)
        if workout is None:
            continue
        if not include_all and workout.discipline not in ("swim", "gym"):
            skipped_other += 1
            continue
        if workout.data_point_id in existing_ids:
            skipped_existing += 1
            continue

        max_hr = fetch_workout_max_hr(
            access_token, workout.start_time_utc, workout.end_time_utc
        )
        if max_hr is not None:
            workout = replace(workout, max_hr=max_hr)

        dest = target_log_path(logs_dir, workout, planned_paths=planned_paths)
        planned_paths.add(dest)
        content = render_workout_markdown(workout)
        if dry_run:
            max_hr_tag = f", max_hr={workout.max_hr}" if workout.max_hr else ""
            print(
                f"[DRY RUN] Would create {_display_path(dest)} "
                f"({workout.activity_name}, {workout.duration_min:g} min"
                f"{max_hr_tag}, id={workout.data_point_id})"
            )
        else:
            logs_dir.mkdir(parents=True, exist_ok=True)
            dest.write_text(content, encoding="utf-8")
            print(f"Created {_display_path(dest)}")

        existing_ids.add(workout.data_point_id)
        created_count += 1

    print(
        f"Sync complete (after {validated_after}): "
        f"{created_count} {'planned' if dry_run else 'created'}, "
        f"{skipped_existing} already imported, "
        f"{skipped_other} non-swim/gym skipped."
    )
    return 0


def _assert_local_only_path(path: Path) -> None:
    """Refuse writing private readiness data into git-tracked repository paths."""
    resolved = path.resolve()
    notes_dir = (REPO_ROOT / ".notes").resolve()
    if resolved.is_relative_to(REPO_ROOT) and not resolved.is_relative_to(notes_dir):
        raise ValueError(
            f"Refusing to write private readiness data to tracked repo path '{path}'. "
            f"Use a path inside .notes/ (default: {DEFAULT_READINESS_PATH}) or outside the repo."
        )


def _date_dict_to_iso(date_obj: Any) -> str | None:
    if not isinstance(date_obj, dict):
        return None
    try:
        return date(
            int(date_obj["year"]), int(date_obj["month"]), int(date_obj["day"])
        ).isoformat()
    except (KeyError, TypeError, ValueError):
        return None


def aggregate_readiness_by_date(
    rhr_points: list[dict[str, Any]],
    hrv_points: list[dict[str, Any]],
    sleep_points: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Combine daily RHR, HRV, and Sleep dataPoints into a date-keyed dict."""
    by_date: dict[str, dict[str, Any]] = {}

    for point in rhr_points:
        rhr = point.get("dailyRestingHeartRate") or {}
        day = _date_dict_to_iso(rhr.get("date"))
        bpm = _to_optional_int(rhr.get("beatsPerMinute"))
        if day and bpm is not None:
            by_date.setdefault(day, {})["resting_hr_bpm"] = bpm

    for point in hrv_points:
        hrv = point.get("dailyHeartRateVariability") or {}
        day = _date_dict_to_iso(hrv.get("date"))
        if not day:
            continue
        entry = by_date.setdefault(day, {})
        avg_ms = _to_optional_float(hrv.get("averageHeartRateVariabilityMilliseconds"))
        deep_ms = _to_optional_float(
            hrv.get("deepSleepRootMeanSquareOfSuccessiveDifferencesMilliseconds")
        )
        non_rem = _to_optional_int(hrv.get("nonRemHeartRateBeatsPerMinute"))
        if avg_ms is not None:
            entry["hrv_avg_ms"] = round(avg_ms, 2)
        if deep_ms is not None:
            entry["hrv_deep_sleep_rmssd_ms"] = round(deep_ms, 2)
        if non_rem is not None:
            entry["non_rem_hr_bpm"] = non_rem

    for point in sleep_points:
        sleep = point.get("sleep") or {}
        interval = sleep.get("interval") or {}
        start_raw = str(interval.get("startTime", "")).strip()
        end_raw = str(interval.get("endTime", "")).strip()
        if not start_raw or not end_raw:
            continue
        start_local = _parse_local_datetime(start_raw, interval.get("startUtcOffset"))
        end_local = _parse_local_datetime(end_raw, interval.get("endUtcOffset"))
        wake_day = end_local.strftime("%Y-%m-%d")
        in_bed_min = round(
            max(0.0, (end_local - start_local).total_seconds()) / 60.0, 1
        )

        stages_sec: dict[str, float] = {}
        for stage in sleep.get("stages") or []:
            s_start = str(stage.get("startTime", "")).strip()
            s_end = str(stage.get("endTime", "")).strip()
            s_type = str(stage.get("type", "")).strip().lower()
            if not s_start or not s_end or not s_type:
                continue
            dt0 = datetime.fromisoformat(s_start.replace("Z", "+00:00"))
            dt1 = datetime.fromisoformat(s_end.replace("Z", "+00:00"))
            stages_sec[s_type] = stages_sec.get(s_type, 0.0) + max(
                0.0, (dt1 - dt0).total_seconds()
            )

        stages_min = {k: int(round(v / 60.0)) for k, v in stages_sec.items() if v > 0}
        asleep_min = sum(v for k, v in stages_min.items() if k != "awake")
        session_record: dict[str, Any] = {
            "start": start_local.strftime("%Y-%m-%d %H:%M"),
            "end": end_local.strftime("%Y-%m-%d %H:%M"),
            "time_in_bed_min": in_bed_min,
            "asleep_min": asleep_min if stages_min else int(round(in_bed_min)),
        }
        if stages_min:
            session_record["stages_min"] = stages_min

        entry = by_date.setdefault(wake_day, {})
        existing_sleep = entry.get("sleep")
        if (
            existing_sleep is None
            or session_record["time_in_bed_min"] > existing_sleep["time_in_bed_min"]
        ):
            entry["sleep"] = session_record

    return dict(sorted(by_date.items(), reverse=True))


def cmd_readiness(
    config_dir: Path,
    output_path: Path,
    after_date: str,
    dry_run: bool,
) -> int:
    """Fetch daily Resting HR, HRV, and Sleep into a local-only gitignored JSON file."""
    _assert_local_only_path(output_path)
    validated_after = _validate_iso_date(after_date)
    config = load_config(config_dir)
    access_token = get_valid_access_token(config_dir, config)

    rhr_points = _fetch_paginated_data_points(
        access_token,
        GOOGLE_HEALTH_RHR_URL,
        f'daily_resting_heart_rate.date >= "{validated_after}"',
        allow_missing_scope=True,
    )
    hrv_points = _fetch_paginated_data_points(
        access_token,
        GOOGLE_HEALTH_HRV_URL,
        f'daily_heart_rate_variability.date >= "{validated_after}"',
        allow_missing_scope=True,
    )
    sleep_points = _fetch_paginated_data_points(
        access_token,
        GOOGLE_HEALTH_SLEEP_URL,
        f'sleep.interval.civil_end_time >= "{validated_after}T00:00:00"',
        allow_missing_scope=True,
    )

    fetched = aggregate_readiness_by_date(rhr_points, hrv_points, sleep_points)
    existing: dict[str, Any] = {}
    if output_path.exists():
        raw_existing = json.loads(output_path.read_text(encoding="utf-8"))
        if isinstance(raw_existing, dict) and isinstance(
            raw_existing.get("days"), dict
        ):
            existing = dict(raw_existing["days"])

    merged = {**existing, **fetched}
    sorted_days = dict(sorted(merged.items(), reverse=True))
    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "days": sorted_days,
    }

    if dry_run:
        print(
            f"[DRY RUN] Would write {len(fetched)} day(s) "
            f"(total {len(sorted_days)}) to {_display_path(output_path)}"
        )
    else:
        _write_secure_json(output_path, payload)
        print(
            f"Saved {len(fetched)} day(s) (total {len(sorted_days)}) "
            f"to {_display_path(output_path)} (0600, local-only)."
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Sync Pixel Watch 2 / Google Health API v4 workouts into Training/Logs/."
    )
    parser.add_argument(
        "--config-dir",
        type=Path,
        default=DEFAULT_CONFIG_DIR,
        help=f"Directory storing config.json and tokens.json (default: {DEFAULT_CONFIG_DIR})",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("init", help="Create starter config.json outside the repo")
    subparsers.add_parser("auth", help="Authenticate with Google OAuth 2.0 (PKCE)")

    sync_parser = subparsers.add_parser("sync", help="Fetch and import new workouts")
    sync_parser.add_argument(
        "--days",
        type=int,
        default=30,
        help="Lookback window in days if --after is not set (default: 30)",
    )
    sync_parser.add_argument(
        "--after",
        type=str,
        default=None,
        help="Fetch exercises on/after YYYY-MM-DD (overrides --days)",
    )
    sync_parser.add_argument(
        "--logs-dir",
        type=Path,
        default=DEFAULT_LOGS_DIR,
        help=f"Destination Obsidian logs folder (default: {DEFAULT_LOGS_DIR})",
    )
    sync_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview files that would be created without writing to disk",
    )
    sync_parser.add_argument(
        "--include-all",
        action="store_true",
        help="Import all Google Health exercise types instead of only swim/gym",
    )

    readiness_parser = subparsers.add_parser(
        "readiness",
        help="Fetch local-only daily Resting HR, HRV, and Sleep into .notes/",
    )
    readiness_parser.add_argument(
        "--days",
        type=int,
        default=30,
        help="Lookback window in days if --after is not set (default: 30)",
    )
    readiness_parser.add_argument(
        "--after",
        type=str,
        default=None,
        help="Fetch readiness metrics on/after YYYY-MM-DD (overrides --days)",
    )
    readiness_parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_READINESS_PATH,
        help=f"Local-only JSON path inside .notes/ or outside repo (default: {DEFAULT_READINESS_PATH})",
    )
    readiness_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview readiness sync without writing to disk",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "init":
        return cmd_init(args.config_dir)
    if args.command == "auth":
        return cmd_auth(args.config_dir)
    if args.command == "sync":
        if args.days < 0:
            parser.error("--days must be a non-negative integer.")
        after_date = (
            _validate_iso_date(args.after)
            if args.after is not None
            else (date.today() - timedelta(days=args.days)).isoformat()
        )
        return cmd_sync(
            config_dir=args.config_dir,
            logs_dir=args.logs_dir,
            after_date=after_date,
            dry_run=args.dry_run,
            include_all=args.include_all,
        )
    if args.command == "readiness":
        if args.days < 0:
            parser.error("--days must be a non-negative integer.")
        after_date = (
            _validate_iso_date(args.after)
            if args.after is not None
            else (date.today() - timedelta(days=args.days)).isoformat()
        )
        return cmd_readiness(
            config_dir=args.config_dir,
            output_path=args.output,
            after_date=after_date,
            dry_run=args.dry_run,
        )
    return 1


if __name__ == "__main__":
    sys.exit(main())
