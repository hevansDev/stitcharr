# Artwork to cross stitch

Stitch each piece, scan or photograph it flat and square-on, cut out the background so it is
transparent, and save it as a PNG under the name below. Sizes are suggestions; on 14-count aida,
24 stitches is about 4.4 cm and 64 stitches about 11.6 cm.

## Where the files go

- In-app icons: `src/floss_matcher/resources/icons/`. Add `NAME.png` and delete `NAME.svg`.
  Use a square of 96 px or more.
- App icon: `assets/app-icon.png`, a square of 1024 px or more. Then run `python tools/app_icons.py`
  and rebuild the apps from fresh.

A PNG keeps its own thread colours. It won't change colour for dark mode or for the selected tab,
so pick colours that read on both white and near-black (a mid-tone works well).

## The list

| Done | File | Where it appears | Suggested grid |
| --- | --- | --- | --- |
| [ ] | `app-icon.png` | Home screen, Dock and app list (solid background, no transparency) | 64 × 64 |
| [ ] | `search.png` | Search tab | 24 × 24 |
| [ ] | `stash.png` | My stash tab | 24 × 24 |
| [ ] | `patterns.png` | Patterns tab | 24 × 24 |
| [ ] | `palettes.png` | Palettes tab | 24 × 24 |
| [ ] | `friends.png` | Friends tab | 24 × 24 |
| [ ] | `account.png` | Account tab | 24 × 24 |
| [ ] | `camera.png` | "From a photo" button beside thread number boxes | 24 × 24 |
| [ ] | `star-off.png` | Thread not in your stash | 20 × 20 |
| [ ] | `star-on.png` | Thread in your stash (make it clearly different from `star-off`) | 20 × 20 |
| [ ] | `chevron.png` | Arrow on sections that open | 12 × 12 |
| [ ] | `back.png` | Back arrow | 12 × 12 |
| [ ] | `top.png` | "Top" button | 12 × 12 |

The last three are drawn very small, so keep them bold and simple, or leave the plain ones in place.
