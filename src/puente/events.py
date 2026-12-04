"""
Match source events to existing events by date, venue and artist. Deterministic.
"""

import re
from collections import Counter
from difflib import SequenceMatcher

from puente import normalize as n

VENUE_THRESHOLD = 0.75
ARTIST_THRESHOLD = 0.85
SMALL_WORDS = {"de", "del", "la", "el", "les", "els", "the"}


def similarity(a, b):
    return SequenceMatcher(None, a, b).ratio()


def venue_words(venue):
    words = re.findall(r"[a-z0-9]+", n.strip_accents(venue).lower())
    return [w for w in words if w not in SMALL_WORDS]


def venue_similarity(a, b):
    """Compare venues word by word, ignoring order: 'Castell (Jardins)' = 'Jardins del Castell'."""
    short, long = sorted((venue_words(a), venue_words(b)), key=len)
    if not short:
        return 0.0
    if len(short) >= 2 and set(short) <= set(long):  # 'Moll de la Cala (Port)'
        return 1.0
    return sum(max(similarity(w, other) for other in long) for w in short) / len(long)


SEPARATORS = " -–—:·|,"
# What is left of a festival title when it only says which day it is.
DAY_LABEL = re.compile(r"(\d+\.\s*)?(tag|día|dia|day)(\s*\d+)?", re.IGNORECASE)


def split_event_text(text, known_series):
    """
    Return (series, artist) from an event title such as 'CICLO FARO 26 - DUO BRISA'.
    If no known series appears, series is None and the whole text is the artist.
    """
    for series in sorted(known_series, key=len, reverse=True):
        pattern = re.escape(series) + r"(\s+\d{2,4}\b)?"
        if re.search(pattern, text, re.IGNORECASE):
            rest = re.sub(pattern, " ", text, flags=re.IGNORECASE)
            rest = rest.strip(SEPARATORS)
            rest = re.sub(r"^en\s+|\s+en$", "", rest, flags=re.IGNORECASE)
            return series, n.fix_case(rest.strip(SEPARATORS))
    return None, n.fix_case(text)


# Name keys of the words that mean "several artists".
VARIOUS = {n.name_key(w) for w in (
    "varios", "varios artistas", "various", "various artists", "V.A.", "diverse",
    "verschiedene", "verschiedene Künstler", "Div. Interpreten")}


def same_artist(a, b):
    a, b = n.name_key(a) or "", n.name_key(b) or ""
    if a in VARIOUS and b in VARIOUS:
        return True
    return similarity(a, b) >= ARTIST_THRESHOLD


def group_events(records, known_series):
    """Group source rows that describe the same event, however it is written."""
    groups = []
    for record in records:
        series, artist = split_event_text(record["event_text"], known_series)
        # The artist column says who plays better than a title does.
        artist = n.fix_case(record.get("artist") or "") or artist
        if series and DAY_LABEL.fullmatch(artist):
            artist = "Varios"  # a festival day: the warehouse word for several artists
        for group in groups:
            if (group["event_date"] == record["event_date"]
                    and same_artist(group["artist"], artist)
                    and venue_similarity(group["venue"], record["venue"]) >= VENUE_THRESHOLD):
                break
        else:
            group = {"event_date": record["event_date"], "venue": record["venue"],
                     "series": series, "artist": artist, "source_names": [], "rows": [],
                     "venues": Counter()}
            groups.append(group)
        group["series"] = group["series"] or series
        if record["event_text"] not in group["source_names"]:
            group["source_names"].append(record["event_text"])
        group["rows"].append(record["row"])
        group["venues"][record["venue"]] += 1
    for group in groups:
        group["venue"] = group.pop("venues").most_common(1)[0][0]
    return groups


def match_event(group, existing):
    """Decide whether a group of rows is an existing event, a new one or unresolved."""
    if not group["event_date"] or not group["artist"]:
        return None, "unresolved", "missing or unreadable date or artist"
    same_place = places_taken(group, existing)
    matches = [e for e in same_place if same_artist(e["artist"], group["artist"])]
    if len(matches) == 1:
        return matches[0]["event_id"], "existing", "same date, venue and artist"
    if same_place:
        ids = ", ".join(e["event_id"] for e in same_place)
        return None, "unresolved", f"same date and venue as {ids} but the artist does not settle it"
    return None, "new", "no existing event on this date at this venue"


def places_taken(group, existing):
    """Existing events on the same date at the same venue."""
    return [e for e in existing
            if e["event_date"] == group["event_date"]
            and venue_similarity(e["venue"], group["venue"]) >= VENUE_THRESHOLD]


def decision_key(group):
    """Identifies a group of source rows across runs of the same file."""
    return f"{group['event_date']} | " + " / ".join(sorted(group["source_names"]))


def resolve_events(records, existing, decisions=None):
    """
    decisions: {decision_key: existing event_id or "new"}, made by a human for events
    the rules left unresolved. Only the offered candidates or "new" are accepted.
    """
    known_series = {e["series"] for e in existing if e["series"]}
    known_venues = list(dict.fromkeys(e["venue"] for e in existing))
    events = []
    for number, group in enumerate(group_events(records, known_series), start=1):
        event_id, method, reason = match_event(group, existing)
        # Use the warehouse spelling of the venue when we recognise it.
        for venue in known_venues:
            if venue_similarity(venue, group["venue"]) >= VENUE_THRESHOLD:
                group["venue"] = venue
                break
        candidates = [e["event_id"] for e in places_taken(group, existing)]
        choice = (decisions or {}).get(decision_key(group))
        if method == "unresolved" and choice in candidates:
            event_id, method, reason = choice, "human", "decided by a human"
        elif method == "unresolved" and candidates and choice == "new":
            method, reason = "new", "decided by a human"
        events.append({"key": f"E{number:03d}", "event_id": event_id,
                       "method": method, "reason": reason,
                       "decision_key": decision_key(group),
                       "candidates": candidates if method == "unresolved" else [], **group})
    return events
