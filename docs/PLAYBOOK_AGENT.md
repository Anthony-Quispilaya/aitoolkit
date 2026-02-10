# Playbook for AI Agents

## Goal
Answer: “What’s the latest, trustworthy information about X, and where did it come from?” and store it for reuse.

## Default workflow
1) `research doctor` (validate environment and storage)
2) `research search "<query>" --max-sources 20 --depth 3 --recency-days 30` (collect sources, summarize, store)
3) `research show <id>` (review summary + citations)
4) Locate artifacts under `research_library/workspaces/<workspace>/topics/<topic>/entries/<timestamp>_<id>/`
5) Optional: `research review <path>...` to get feedback on artifacts (requires Gemini key)

## Quality checklist
- Prefer official docs and reputable organizations
- Cross-check key claims across multiple sources
- Note what might be missing or uncertain
- Keep outputs free of secrets
