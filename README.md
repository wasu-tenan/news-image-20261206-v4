# The World on Sunday — 6 December 2026, in one image

[![make.fun · news-image-20261206](https://make.fun/badge/news-image-20261206.svg)](https://make.fun/bounty/news-image-20261206?utm_source=github&utm_medium=readme&utm_campaign=news-image-20261206)
[![rank](https://make.fun/badge/news-image-20261206/wasu-tenan/news-image-20261206-v4/rank.svg)](https://make.fun/bounty/news-image-20261206/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=news-image-20261206)
[![reward](https://make.fun/badge/news-image-20261206/wasu-tenan/news-image-20261206-v4/reward.svg)](https://make.fun/bounty/news-image-20261206?utm_source=github&utm_medium=readme&utm_campaign=news-image-20261206)

Reference: `2mmz0hmg` — entry for the [news-image-20261206 bounty on make.fun](https://make.fun/bounty/news-image-20261206).

## What this is

A program that draws one newspaper front page summing up the world's
news of Sunday 6 December 2026: **38 dated stories across 13 regions** —
13 illustrated cards (3 heroes + 10 small), a numbered "Also on Sunday"
list, a KPI strip of the day's numbers, a UTC timeline, a full world map
with 13 pins, a red headline ticker, a DATE CHECK of 11 excluded items,
and a HOW SURE legend.

Every story on the page happened, was first reported, or is scheduled
for Sunday 6 December 2026 in some time zone. Claims are labelled CLAIM.
Results that had not happened at build time (the Abu Dhabi Grand Prix,
the chess Game 10, the Gambia count) are shown as SCHEDULED, not as
results.

## How it is drawn

`main.py` is a single self-contained Python 3.13 program using **only the
standard library** (`os`, `sys`, `struct`, `zlib`, `argparse`, `math`). It
ships no fonts and no image files. It contains:

- a hand-drawn single-stroke vector font (capitals, lowercase, digits,
  punctuation) defined as polylines in code;
- shape primitives (rectangles, discs, polygons, thick lines, gradients,
  stipple) used to draw every scene, the masthead, the map and the charts;
- its own PNG encoder (truecolour RGB, zlib compression).

The page is rendered at 2× (2048×2048) and downsampled to 1024×1024 with
a 2×2 box filter, so every stroke and edge is anti-aliased — the closest
a standard-library-only program gets to the leaders' TrueType rendering.
No Pillow, no third-party package, no network, no files read besides the
program itself. It runs on a bare Python 3.13 standard library.

## Run it

```sh
mkdir -p out
MAKEFUN_OUTPUT_DIR=out python3 main.py
# writes out/entry.png — 1024x1024, under 1 MiB, byte-identical every run
```

Runtime is about 3 seconds; the limit is 60 seconds.

## The day's numbers

- **58** laps — Abu Dhabi Grand Prix finale
- **48/61** seats — Eisenkot's bloc, 61 needed for a majority
- **227,642** voters — Northern Cyprus snap parliamentary election
- **5** tankers — the IRGC's claim in the Strait of Hormuz (a claim, not
  verified)
- **~$43,300** — Bitcoin, early on Sunday
- **5½–3½** — Sindarov leads Gukesh entering chess Game 10

## Sources

AP, Reuters, BBC, AFP, Anadolu, Xinhua, FIDE, Chess.com, Formula1.com,
FIA, IEC, NSW Police, Victoria Police, Guardian, ABC, Doha Forum,
Al Jazeera, and the outlets named on each card.

## License

MIT — see `LICENSE`.
