# clone_plan.md

This is a locally runnable *recreation* plan. It does not copy third-party HTML/CSS/assets.

- Target URL: https://example.com
- Domain: example.com
- Desktop session: fc9d46ded611
- Mobile session: ec45ce874faf

## Pipeline
1) Capture + analysis (already done via snapshot sessions).
2) Build layout skeleton (header/nav/sections/footer).
3) Apply tokens (colors/typography/spacing approximations).
4) Replace imagery/icons with licensed/custom assets.
5) Validate against snapshots (desktop + mobile).

## Local run
- Run: `python -m http.server 8000` (from this clone directory)
- Open: http://127.0.0.1:8000

