# ADR 049: His own maps, offline, for saved trips

Status: accepted, 2027-01-01.

## Decision

- The phone page draws a real map with **Leaflet**, vendored in `ui/phone/map/` so it loads with no internet.
- Map tiles come from **OpenStreetMap** through TRAVO's own proxy, `/phone/tiles/{z}/{x}/{y}.png`, which caches
  each tile on disk. Free, no key, no account.
- The tile path is under `/phone/` on purpose: the service worker's scope is `/phone`, so it can cache the
  tiles too. Saving a trip pre-fetches the tiles for its area, so that area shows and navigates **offline**.
- Navigation uses the route saved with the trip (its line and turns): a live GPS dot, distance to the
  destination, the next turn, and it speaks the turn aloud.

## Limits (honest)

- A **brand-new** route cannot be computed with no internet (that needs a whole country's road graph on the
  phone). New routes are computed once online, then cached and navigable offline after that.
- Turn-by-turn is matched to progress along the saved line, not to centimetre GPS — good enough to follow,
  not a substitute for a dedicated sat-nav.
