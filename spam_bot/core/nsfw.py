"""Local NSFW image check via NudeNet (ONNX, CPU, MIT-licensed).

No cloud Vision call here: an ambiguous result returns None so the caller can
ask a human admin instead. ponytail: tune thresholds/classes against real data.
"""
import logging

_detector = None

# NudeNet v3 classes that signal explicit nudity.
_EXPOSED = (
    "FEMALE_BREAST_EXPOSED", "FEMALE_GENITALIA_EXPOSED",
    "MALE_GENITALIA_EXPOSED", "BUTTOCKS_EXPOSED", "ANUS_EXPOSED",
)
_HIGH = 0.6  # >= this on an exposed class -> explicit
_LOW = 0.4   # < this -> clean; between -> ambiguous (admin review)

# "Covered but revealing" classes: NOT nudity (so never an auto-ban), but a
# human moderator should glance. A high score here -> "suspicious" -> admin alert.
_SUGGESTIVE = (
    "FEMALE_BREAST_COVERED", "FEMALE_GENITALIA_COVERED", "BUTTOCKS_COVERED",
)
_SUGGESTIVE_HIGH = 0.7  # >= this on a covered-revealing class -> review (no action)


def _get():
    global _detector
    if _detector is None:
        from nudenet import NudeDetector
        _detector = NudeDetector()  # lazy: only pay the load if a photo is checked
    return _detector


def check(image_bytes: bytes):
    """True = explicit, False = clean, None = ambiguous / check failed."""
    try:
        dets = _get().detect(image_bytes)
    except Exception as e:
        logging.error(f"NudeNet check failed: {e}")
        return None
    score = max((d["score"] for d in dets if d["class"] in _EXPOSED), default=0.0)
    if score >= _HIGH:
        return True
    if score < _LOW:
        return False
    return None


def assess(image_bytes) -> str | None:
    """Richer verdict for profile scans:
      'explicit'   -> clear nudity (caller auto-acts: ban + delete)
      'suspicious' -> revealing-but-covered or ambiguous nudity: a human should
                      look (caller alerts admins and takes NO automatic action)
      'clean'      -> nothing notable
      None         -> check failed / model unavailable (caller does nothing)
    """
    try:
        dets = _get().detect(image_bytes)
    except Exception as e:
        logging.error(f"NudeNet assess failed: {e}")
        return None
    exposed = max((d["score"] for d in dets if d["class"] in _EXPOSED), default=0.0)
    if exposed >= _HIGH:
        return "explicit"
    suggestive = max((d["score"] for d in dets if d["class"] in _SUGGESTIVE), default=0.0)
    # Ambiguous nudity (0.4–0.6 on an exposed class) OR a strongly revealing covered
    # shot -> worth a human glance, but never an auto-ban.
    if exposed >= _LOW or suggestive >= _SUGGESTIVE_HIGH:
        return "suspicious"
    return "clean"
