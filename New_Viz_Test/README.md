# New_Viz_Test

Replacement-ready carousel prototype for FantasyXII.

## What it builds

The prototype outputs a light-theme, single-system carousel under:

- `New_Viz_Test/outputs/matchup_{N}/01_results.png`
- `New_Viz_Test/outputs/matchup_{N}/02_standings.png`
- `New_Viz_Test/outputs/matchup_{N}/03_team_summary.png`
- `New_Viz_Test/outputs/matchup_{N}/04_performance.png`
- `New_Viz_Test/outputs/matchup_{N}/05_mvp.png`

## Design rules

- Same canvas size on every slide
- Same footer on every slide
- Light palette only
- Cumulative summary logic preserved from the existing summary renderer
- Weekly performance view is replaced by a branded performance matrix instead of the old barplot mosaic

## Run it

From the inner project root (`fantasyXII/`):

```bash
python New_Viz_Test/prototype_carousel.py --matchup 1
```

Useful flags:

```bash
python New_Viz_Test/prototype_carousel.py --matchup 1 --skip-mvp
python New_Viz_Test/prototype_carousel.py --matchup 1 --no-sync-daily-stats
python New_Viz_Test/prototype_carousel.py --matchup 1 --out "New_Viz_Test/outputs/custom_run"
```

## Minimal replacement path

Once the visuals are approved, the cleanest swap is:

1. Keep the existing data-loading logic in `fantasyxii/pipeline/carousel.py`
2. Import `build_prototype_carousel` from `New_Viz_Test/prototype_carousel.py`
3. Replace the current call to `build_carousel_images(...)` with a call into the prototype builder
4. Point the prototype output directory at the standard `outputs/matchup_{N}/`

That keeps the current matchup/date/MVP data flow while swapping only the rendering layer.
