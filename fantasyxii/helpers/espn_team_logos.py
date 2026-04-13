"""
Download ESPN fantasy team logos (espn_api Team.logo_url) keyed by team abbreviation.
"""

from __future__ import annotations

from io import BytesIO
from typing import Any

import numpy as np
import requests

from fantasyxii.config import setup_logging
from fantasyxii.espn_client import connect_to_league

log = setup_logging("espn_team_logos")


def load_team_logo_arrays_by_abbrev(
    *,
    size: tuple[int, int] = (48, 48),
) -> dict[str, Any]:
    """
    Returns dict team_abbrev -> RGBA ndarray for use with OffsetImage.
    Missing or failed downloads are omitted.
    """
    out: dict[str, Any] = {}
    try:
        league = connect_to_league()
    except Exception as e:
        log.warning("Could not connect to ESPN for team logos: %s", e)
        return out

    try:
        from PIL import Image

        resample = getattr(Image, "Resampling", Image).LANCZOS
    except ImportError:
        log.warning("Pillow not available for team logos")
        return out

    for t in league.teams:
        url = getattr(t, "logo_url", "") or ""
        if not url:
            continue
        ab = getattr(t, "team_abbrev", None) or getattr(t, "abbrev", None)
        if not ab:
            continue
        try:
            r = requests.get(url, timeout=20)
            r.raise_for_status()
            im = Image.open(BytesIO(r.content)).convert("RGBA")
            im = im.resize(size, resample)
            out[str(ab)] = np.asarray(im)
        except Exception as e:
            log.debug("Logo failed for %s: %s", ab, e)
    log.info("Loaded %d team logos from ESPN", len(out))
    return out
