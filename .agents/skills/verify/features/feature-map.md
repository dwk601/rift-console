# Feature Map (opt-in)

**Reach:** `/#/features` exists only in a build that enables the tour: `VITE_DEMO_FEATURES=true` for `make build` or
`make dev-ui`, or `python3 -B scripts/build_image.py --feature-map` for the image. In a default build the route shows
"Page not found", and the Feature Map is missing from the navigation and the command palette.

**Drive:** open `/#/features` and follow each stop's link to its screen. Selectors are TBD.

**End state that proves it works:**
- A default build shows six screens in the navigation and no Feature Map entry; `/#/features` shows "Page not found".
- An enabled build lists the six working screens in order (`/#/draft`, `/#/brief`, `/#/scouting`, `/#/compare`,
  `/#/plans`, `/#/league`), and each link opens its screen without loading sample data.
- A flag value other than `true` or `false` fails the build instead of silently disabling the tour.

**Synthetic checks:** `npm --prefix web test -- shell.test.tsx vite-config.test.ts` and
`uv run pytest -q tests/image/test_build_environment.py`.
