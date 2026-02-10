from __future__ import annotations

import os
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path
from shutil import which

from research_toolkit.core.interfaces import ConnectivityChecker, Env, LibraryRepository


@dataclass(frozen=True)
class DoctorResult:
    ok: bool
    checks: list[dict]


class DoctorUseCase:
    def __init__(
        self,
        *,
        repo: LibraryRepository,
        library_path: Path,
        env: Env,
        connectivity: ConnectivityChecker,
        known_env_keys: list[str] | None = None,
    ) -> None:
        self._repo = repo
        self._library_path = library_path
        self._env = env
        self._connectivity = connectivity
        self._known_env_keys = known_env_keys or []

    def execute(self) -> DoctorResult:
        checks: list[dict] = []
        ok = True

        def add_check(name: str, passed: bool, detail: str, *, severity: str = "required") -> None:
            nonlocal ok
            checks.append({"name": name, "ok": passed, "detail": detail, "severity": severity})
            if severity == "required" and not passed:
                ok = False

        # Library path / permissions
        try:
            self._library_path.mkdir(parents=True, exist_ok=True)
            add_check("library_path", True, f"Writable: {self._library_path}")
        except Exception as e:  # noqa: BLE001
            add_check("library_path", False, f"Not writable: {e}")

        try:
            self._repo.ensure_initialized()
            add_check("library", True, "Library initialized")
        except Exception as e:  # noqa: BLE001
            add_check("library", False, str(e))

        # .env presence (informational)
        try:
            env_file = Path.cwd() / ".env"
            if env_file.exists():
                add_check("env_file", True, "Found .env", severity="warn")
            else:
                add_check(
                    "env_file",
                    False,
                    "No .env found (ok if providers don't need keys).",
                    severity="warn",
                )
        except Exception as e:  # noqa: BLE001
            add_check("env_file", False, f"Unable to check .env: {e}", severity="warn")

        # Provider keys (never print values)
        if self._known_env_keys:
            present = [k for k in self._known_env_keys if self._env.get(k)]
            if present:
                add_check(
                    "env_keys",
                    True,
                    f"Detected configured keys: {', '.join(present)}",
                    severity="warn",
                )
            else:
                add_check(
                    "env_keys",
                    True,
                    "No known provider keys detected (ok if current providers don't require keys).",
                    severity="warn",
                )

        # Connectivity check (warning)
        try:
            net_ok, detail = self._connectivity.check()
            add_check("connectivity", net_ok, detail, severity="warn")
        except Exception as e:  # noqa: BLE001
            add_check("connectivity", False, f"Connectivity check failed: {e}", severity="warn")

        # Site toolchain readiness (warning)
        # These checks are best-effort and should not fail the overall doctor.
        try:
            gemini_ok = bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))
            gemini_msg = (
                "Gemini configured."
                if gemini_ok
                else "Gemini not configured (site clone will use fallback)."
            )
            add_check(
                "gemini_configured",
                True,
                gemini_msg,
                severity="warn",
            )
        except Exception as e:  # noqa: BLE001
            add_check(
                "gemini_configured",
                True,
                f"Unable to check Gemini env vars: {e}",
                severity="warn",
            )

        try:
            if find_spec("playwright") is None:
                add_check(
                    "site_playwright",
                    False,
                    "Playwright not installed (required for `research site snap`).",
                    severity="warn",
                )
            else:
                add_check(
                    "site_playwright",
                    True,
                    "Playwright available.",
                    severity="warn",
                )
        except Exception as e:  # noqa: BLE001
            add_check("site_playwright", False, f"Unable to check Playwright: {e}", severity="warn")

        try:
            if find_spec("playwright") is not None:
                try:
                    from playwright.sync_api import sync_playwright  # type: ignore

                    with sync_playwright() as p:
                        browser = p.chromium.launch(headless=True)
                        browser.close()

                    add_check(
                        "site_chromium",
                        True,
                        "Chromium is installed for Playwright.",
                        severity="warn",
                    )
                except Exception as e:  # noqa: BLE001
                    add_check(
                        "site_chromium",
                        False,
                        (
                            "Chromium not available for Playwright. "
                            "Run: `python -m playwright install --with-deps chromium`. "
                            f"({type(e).__name__})"
                        ),
                        severity="warn",
                    )
        except Exception as e:  # noqa: BLE001
            add_check("site_chromium", False, f"Unable to check Chromium: {e}", severity="warn")

        # Site output dir (warning)
        try:
            # library_path == <base_dir>/workspaces/<workspace>
            base_dir = self._library_path.parent.parent
            sites_dir = base_dir / "sites" / "workspaces"
            sites_dir.mkdir(parents=True, exist_ok=True)
            add_check("site_library_path", True, f"Writable: {sites_dir}", severity="warn")
        except Exception as e:  # noqa: BLE001
            add_check("site_library_path", False, f"Not writable: {e}", severity="warn")

        # Env readiness for optional site commands (warning)
        try:
            add_check(
                "site_openai_key",
                bool(self._env.get("OPENAI_API_KEY")),
                "OPENAI_API_KEY set (enables `research site critique`)."
                if self._env.get("OPENAI_API_KEY")
                else "OPENAI_API_KEY not set (site critique unavailable).",
                severity="warn",
            )
        except Exception as e:  # noqa: BLE001
            add_check(
                "site_openai_key",
                False,
                f"Unable to check OPENAI_API_KEY: {e}",
                severity="warn",
            )

        # Best-effort: OpenAI vision readiness hint for snapshot-driven cloning.
        try:
            openai_key_ok = bool(self._env.get("OPENAI_API_KEY"))
            requests_ok = find_spec("requests") is not None
            add_check(
                "site_openai_vision",
                True,
                (
                    "OpenAI key + requests available (vision-based clone refinement enabled; "
                    "set --openai-model if needed)."
                    if (openai_key_ok and requests_ok)
                    else "OpenAI vision not ready (missing OPENAI_API_KEY or requests)."
                ),
                severity="warn",
            )
        except Exception as e:  # noqa: BLE001
            add_check(
                "site_openai_vision",
                True,
                f"Unable to check OpenAI vision readiness: {e}",
                severity="warn",
            )

        # Optional helpers for convenience features
        try:
            pillow_installed = find_spec("PIL") is not None
            add_check(
                "site_pillow",
                pillow_installed,
                (
                    "Pillow installed (enables WEBP output + similarity comparison)."
                    if pillow_installed
                    else "Pillow not installed (WEBP + similarity unavailable)."
                ),
                severity="warn",
            )
        except Exception as e:  # noqa: BLE001
            add_check("site_pillow", False, f"Unable to check Pillow: {e}", severity="warn")

        try:
            yaml_installed = find_spec("yaml") is not None
            add_check(
                "site_pyyaml",
                yaml_installed,
                (
                    "PyYAML installed (allows YAML selectors files)."
                    if yaml_installed
                    else "PyYAML not installed (YAML selectors unavailable)."
                ),
                severity="warn",
            )
        except Exception as e:  # noqa: BLE001
            add_check("site_pyyaml", False, f"Unable to check PyYAML: {e}", severity="warn")

        # Local clone output dir (warning)
        try:
            clones_dir = Path.cwd() / "clones"
            clones_dir.mkdir(parents=True, exist_ok=True)
            add_check("site_clones_path", True, f"Writable: {clones_dir}", severity="warn")
        except Exception as e:  # noqa: BLE001
            add_check("site_clones_path", False, f"Not writable: {e}", severity="warn")

        # Best-effort browser opening support (warning)
        try:
            has_xdg_open = which("xdg-open") is not None
            add_check(
                "site_xdg_open",
                has_xdg_open,
                "xdg-open available (site run can auto-open browser)."
                if has_xdg_open
                else "xdg-open not found (you may need to open the URL manually).",
                severity="warn",
            )
        except Exception as e:  # noqa: BLE001
            add_check("site_xdg_open", False, f"Unable to check xdg-open: {e}", severity="warn")

        return DoctorResult(ok=ok, checks=checks)
