# TODO

- Refactor the Arena Advanced Explorer (`index.html`) to reduce Chrome memory usage by:
  - Pre-aggregating per-champion/per-augment stats offline or server-side (e.g., via Python scripts) and loading smaller JSON summaries instead of the full `arena_participants_named_filled.csv` and `arena_items.csv`.
  - Avoiding duplicate in-memory structures where possible (for example, not storing the same match data both in `gamesByChamp` and every augment’s `matches` array).
