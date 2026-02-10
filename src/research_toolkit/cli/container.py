from __future__ import annotations

import os
from pathlib import Path

from research_toolkit.adapters.storage.filesystem_repo import FilesystemLibraryRepository
from research_toolkit.infra.clock import UtcClock
from research_toolkit.infra.connectivity import HttpConnectivityChecker
from research_toolkit.infra.env import OsEnv
from research_toolkit.infra.http_fetcher import RequestsFetcher
from research_toolkit.infra.id_gen import DeterministicIdGenerator
from research_toolkit.infra.providers.ddg_search import DuckDuckGoSearchProvider
from research_toolkit.infra.rate_limit import (
    MinIntervalRateLimiter,
    RateLimitedFetcher,
    RateLimitedSearchProvider,
)
from research_toolkit.infra.reviewers.gemini_multimodal import GeminiArtifactReviewer
from research_toolkit.infra.summarizers.gemini_text import GeminiTextSummarizer
from research_toolkit.infra.summarizers.heuristic import HeuristicSummarizer
from research_toolkit.site.adapters.storage.filesystem_site_repo import FilesystemSiteRepository
from research_toolkit.site.infra.openai_chatgpt import OpenAIChatGPTCritiqueEngine
from research_toolkit.site.infra.playwright_engine import PlaywrightScreenshotEngine
from research_toolkit.site.use_cases.clone_bundle import CloneBundleUseCase
from research_toolkit.site.use_cases.clone_project import CloneProjectUseCase
from research_toolkit.site.use_cases.critique import CritiqueUseCase
from research_toolkit.site.use_cases.snap import SnapUseCase
from research_toolkit.use_cases.add_url import AddUrlUseCase
from research_toolkit.use_cases.deep_research import DeepResearchUseCase
from research_toolkit.use_cases.doctor import DoctorUseCase
from research_toolkit.use_cases.list_entries import ListEntriesUseCase
from research_toolkit.use_cases.review_artifacts import ReviewArtifactsUseCase
from research_toolkit.use_cases.search import SearchUseCase
from research_toolkit.use_cases.show_entry import ShowEntryUseCase


class Container:
    def __init__(self, *, base_dir: Path, workspace: str) -> None:
        self.repo = FilesystemLibraryRepository(base_dir=base_dir, workspace=workspace)
        self.clock = UtcClock()
        self.id_gen = DeterministicIdGenerator()

        min_interval_s = float(os.getenv("RESEARCH_MIN_INTERVAL_S", "0.2"))
        limiter = MinIntervalRateLimiter(min_interval_s=min_interval_s)

        self.search_provider = RateLimitedSearchProvider(
            DuckDuckGoSearchProvider(),
            limiter=limiter,
        )
        self.fetcher = RateLimitedFetcher(RequestsFetcher(), limiter=limiter)
        # Prefer Gemini summarizer when configured; fall back to heuristic.
        if os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"):
            self.summarizer = GeminiTextSummarizer()
        else:
            self.summarizer = HeuristicSummarizer()
        self.env = OsEnv()
        self.connectivity = HttpConnectivityChecker()

        self.search_uc = SearchUseCase(
            search_provider=self.search_provider,
            fetcher=self.fetcher,
            summarizer=self.summarizer,
            repo=self.repo,
            id_generator=self.id_gen,
            clock=self.clock,
        )
        self.deep_search_uc = DeepResearchUseCase(
            search_provider=self.search_provider,
            fetcher=self.fetcher,
            summarizer=self.summarizer,
            repo=self.repo,
            id_generator=self.id_gen,
            clock=self.clock,
        )
        self.add_url_uc = AddUrlUseCase(
            fetcher=self.fetcher,
            summarizer=self.summarizer,
            repo=self.repo,
            id_generator=self.id_gen,
            clock=self.clock,
        )
        self.list_uc = ListEntriesUseCase(self.repo)
        self.show_uc = ShowEntryUseCase(self.repo)
        self.doctor_uc = DoctorUseCase(
            repo=self.repo,
            library_path=base_dir / "workspaces" / workspace,
            env=self.env,
            connectivity=self.connectivity,
            known_env_keys=[
                "OPENAI_API_KEY",
                "GEMINI_API_KEY",
                "ANTHROPIC_API_KEY",
                "SERPAPI_API_KEY",
                "TAVILY_API_KEY",
            ],
        )

        self.reviewer = None
        self.review_uc = None
        if os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"):
            try:
                self.reviewer = GeminiArtifactReviewer()
                self.review_uc = ReviewArtifactsUseCase(
                    reviewer=self.reviewer,
                    repo=self.repo,
                    id_generator=self.id_gen,
                    clock=self.clock,
                )
            except Exception:
                # Reviewer is optional; CLI will surface a helpful error.
                self.reviewer = None
                self.review_uc = None

        # --- Site tools (screenshots / critique / clone bundle) ---
        self.site_repo = FilesystemSiteRepository(base_dir=base_dir)
        self.site_screenshot_engine = PlaywrightScreenshotEngine()
        self.site_snap_uc = SnapUseCase(
            engine=self.site_screenshot_engine,
            repo=self.site_repo,
            id_generator=self.id_gen,
            clock=self.clock,
        )

        self.site_critique_engine = None
        self.site_critique_uc = None
        if os.getenv("OPENAI_API_KEY"):
            try:
                self.site_critique_engine = OpenAIChatGPTCritiqueEngine()
                self.site_critique_uc = CritiqueUseCase(
                    repo=self.site_repo,
                    engine=self.site_critique_engine,
                )
            except Exception:
                self.site_critique_engine = None
                self.site_critique_uc = None

        self.site_clone_uc = CloneBundleUseCase(repo=self.site_repo)

        self.site_clone_project_uc = CloneProjectUseCase(
            snap_uc=self.site_snap_uc,
            repo=self.site_repo,
            id_generator=self.id_gen,
            clock=self.clock,
        )
