# clone_plan.md

This is a locally runnable *recreation* plan. It does not copy third-party HTML/CSS/assets.

- Target URL: https://youtube.com
- Domain: youtube.com
- Desktop session: e94829fcd584
- Mobile session: 22682c65b9c5

## Pipeline
1) Capture + analysis (already done via snapshot sessions).
2) Build layout skeleton (header/nav/sections/footer).
3) Apply tokens (colors/typography/spacing approximations).
4) Replace imagery/icons with licensed/custom assets.
5) Validate against snapshots (desktop + mobile).

## Local run
- Run: `python -m http.server 8000` (from this clone directory)
- Open: http://127.0.0.1:8000

