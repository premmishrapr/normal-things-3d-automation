"""Trending YouTube Shorts keyword & hashtag discovery for Normal Things 3D.

Combines:
1. Live YouTube Data API v3 mostPopular charts (US & IN Comedy/Animation) when an
   authenticated client is available.
2. Live YouTube Search Suggest autocomplete queries for high-velocity Shorts terms.
3. Policy-safe, high-reach 3D comedy Shorts hashtag/tag curation bounded cleanly
   within YouTube's 500-char tag limit and <= 7 hashtag sweet spot.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import re
import time
import urllib.parse
import urllib.request
from typing import Any

# Policy-safe, high-velocity Shorts hashtags (kept <= 7 in descriptions so all index cleanly)
CURATED_TRENDING_HASHTAGS: tuple[str, ...] = (
    "#Shorts",
    "#Trending",
    "#Viral",
    "#Comedy",
    "#3DAnimation",
    "#FunnyShorts",
    "#Relatable",
)

# High-velocity discovery tags ordered by broad Shorts + niche relevance
CURATED_TRENDING_TAGS: tuple[str, ...] = (
    "shorts",
    "youtube shorts",
    "trending shorts",
    "viral shorts",
    "funny shorts",
    "comedy shorts",
    "3d animation",
    "blender 3d",
    "3d comedy",
    "relatable comedy",
    "animation shorts",
    "trending",
    "viral",
    "overengineering",
    "normal things 3d",
)

SUGGEST_SEEDS: tuple[str, ...] = (
    "youtube shorts trending comedy",
    "3d animation funny shorts",
    "relatable shorts",
)

# Allow only clean comedy/animation/Shorts discovery tokens from live charts/suggests;
# excludes unrelated names, brands, or spammy clickbait terms per YouTube metadata rules.
ALLOWED_TREND_WORDS: frozenset[str] = frozenset(
    {
        "shorts",
        "viral",
        "trending",
        "comedy",
        "funny",
        "meme",
        "memes",
        "relatable",
        "animation",
        "animated",
        "3d",
        "blender",
        "cgi",
        "sketch",
        "skit",
        "parody",
        "diy",
        "home",
        "house",
        "satisfying",
        "hilarious",
        "genius",
        "overengineering",
        "engineering",
        "chaos",
        "escalates",
        "fails",
        "prank",
        "pov",
        "fyp",
        "explore",
        "trendingshorts",
        "viralshorts",
        "funnyshorts",
        "comedyshorts",
        "3danimation",
        "shortsfeeds",
        "shortsfeed",
    }
)


def _clean_tag_phrase(raw: str) -> str:
    txt = re.sub(r"[^a-zA-Z0-9\s]", " ", str(raw or ""))
    txt = " ".join(txt.split()).strip()
    if len(txt) < 3 or len(txt) > 32:
        return ""
    return txt


def fetch_youtube_suggest_phrases(
    seeds: tuple[str, ...] = SUGGEST_SEEDS,
    timeout: float = 1.8,
) -> list[str]:
    """Fetch public YouTube search autocomplete phrases safely in parallel (never raises)."""
    def _fetch_one(seed: str) -> list[str]:
        out_one: list[str] = []
        try:
            q = urllib.parse.quote(seed)
            url = f"https://suggestqueries.google.com/complete/search?client=youtube&ds=yt&q={q}"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="ignore")
            m = re.search(r"(\[.*\])", raw)
            if not m:
                return out_one
            data = json.loads(m.group(1))
            suggestions = data[1] if isinstance(data, list) and len(data) > 1 else []
            for item in suggestions:
                phrase = item[0] if isinstance(item, list) and item else item
                cleaned = _clean_tag_phrase(str(phrase))
                words = set(cleaned.lower().split())
                if cleaned and (words & ALLOWED_TREND_WORDS):
                    out_one.append(cleaned)
        except Exception:
            pass
        return out_one

    found: list[str] = []
    seen: set[str] = set()
    deadline = time.monotonic() + timeout + 0.3
    pool = ThreadPoolExecutor(max_workers=max(1, min(4, len(seeds))))
    try:
        futures = [pool.submit(_fetch_one, s) for s in seeds]
        for fut in futures:
            rem = max(0.05, deadline - time.monotonic())
            try:
                for cleaned in fut.result(timeout=rem):
                    if cleaned.lower() not in seen:
                        seen.add(cleaned.lower())
                        found.append(cleaned)
            except Exception:
                continue
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return found[:12]


def fetch_youtube_chart_trends(
    youtube_client: Any = None,
    regions: tuple[str, ...] = ("US",),
    categories: tuple[str, ...] = ("23", "1"),
) -> dict[str, list[str]]:
    """Query YouTube mostPopular charts for safe high-velocity comedy/animation tags & hashtags."""
    if youtube_client is None:
        return {"tags": [], "hashtags": []}

    tag_freq: dict[str, int] = {}
    hash_freq: dict[str, int] = {}

    for region in regions:
        for cat in categories:
            try:
                resp = (
                    youtube_client.videos()
                    .list(
                        part="snippet",
                        chart="mostPopular",
                        regionCode=region,
                        videoCategoryId=cat,
                        maxResults=15,
                    )
                    .execute()
                )
            except Exception:
                continue

            for item in resp.get("items", []):
                snip = item.get("snippet", {})
                title = str(snip.get("title", ""))
                desc = str(snip.get("description", ""))
                tags = snip.get("tags", []) or []

                for ht in re.findall(r"#([A-Za-z0-9_]{3,28})", f"{title} {desc}"):
                    low = ht.lower()
                    if low in ALLOWED_TREND_WORDS:
                        canon = f"#{ht}"
                        hash_freq[canon] = hash_freq.get(canon, 0) + 1

                for tg in tags:
                    cleaned = _clean_tag_phrase(str(tg))
                    if not cleaned:
                        continue
                    words = set(cleaned.lower().split())
                    if words & ALLOWED_TREND_WORDS:
                        key = cleaned.lower()
                        tag_freq[key] = tag_freq.get(key, 0) + 1

    sorted_tags = [k for k, _ in sorted(tag_freq.items(), key=lambda kv: (-kv[1], len(kv[0])))]
    sorted_hashes = [k for k, _ in sorted(hash_freq.items(), key=lambda kv: (-kv[1], len(kv[0])))]
    return {"tags": sorted_tags[:12], "hashtags": sorted_hashes[:8]}


def fit_tags_budget(tags: list[str], max_count: int = 15, max_chars: int = 460) -> list[str]:
    """Enforce YouTube's tag uniqueness, count cap, and 500-char total budget."""
    out: list[str] = []
    seen: set[str] = set()
    total_chars = 0

    for raw in tags:
        cleaned = _clean_tag_phrase(raw)
        if not cleaned:
            continue
        low = cleaned.lower()
        if low in seen:
            continue
        add_len = len(cleaned) + (2 if "," in cleaned else 0) + (1 if out else 0)
        if total_chars + add_len > max_chars:
            continue
        out.append(cleaned)
        seen.add(low)
        total_chars += add_len
        if len(out) >= max_count:
            break
    return out


def select_trending_metadata(
    topic: str = "",
    base_tags: list[str] | None = None,
    youtube_client: Any = None,
    enable_network: bool = True,
) -> dict[str, Any]:
    """Build trending Shorts hashtags + tags merged cleanly with topic keywords."""
    live_chart = {"tags": [], "hashtags": []}
    suggest_tags: list[str] = []

    if enable_network:
        if youtube_client is not None:
            live_chart = fetch_youtube_chart_trends(youtube_client)
        suggest_tags = fetch_youtube_suggest_phrases()

    # Build up to 7 crisp high-reach hashtags (#Shorts always first)
    hashtags: list[str] = []
    seen_h: set[str] = set()
    for ht in [*CURATED_TRENDING_HASHTAGS[:5], *live_chart["hashtags"], *CURATED_TRENDING_HASHTAGS[5:]]:
        norm = ht if ht.startswith("#") else f"#{ht}"
        low = norm.lower()
        if low not in seen_h:
            seen_h.add(low)
            hashtags.append(norm)
        if len(hashtags) >= 7:
            break

    # Extract concise 1-2 word topic keywords (e.g. "doorbell", "dripping tap")
    topic_clean = _clean_tag_phrase(topic)
    topic_tags: list[str] = [topic_clean] if topic_clean else []
    for tok in (topic_clean or "").split():
        if len(tok) >= 4 and tok.lower() not in {"with", "from", "that", "this", "your"}:
            topic_tags.append(f"funny {tok}".strip())

    candidate_tags = [
        *live_chart["tags"][:5],
        *CURATED_TRENDING_TAGS[:8],
        *suggest_tags[:4],
        *topic_tags[:2],
        *(base_tags or []),
        *CURATED_TRENDING_TAGS[8:],
    ]
    final_tags = fit_tags_budget(candidate_tags, max_count=15, max_chars=460)
    source = "live+curated" if (live_chart["tags"] or suggest_tags) else "curated"

    return {
        "hashtags": hashtags,
        "tags": final_tags,
        "live_chart_tags": live_chart["tags"],
        "suggest_tags": suggest_tags,
        "source": source,
    }


def format_trending_description(
    raw_description: str,
    topic: str,
    hashtags: list[str],
) -> str:
    """Place witty hook + engagement comment question above crisp trending hashtags."""
    lines = [ln.strip() for ln in str(raw_description or "").splitlines() if ln.strip()]
    body_lines = [ln for ln in lines if not all(tok.startswith("#") for tok in ln.split())]
    body = " ".join(body_lines).strip()
    # Strip trailing inline hashtags from body so we emit one clean hashtag block
    body = re.sub(r"(?:\s+#[A-Za-z0-9_]+)+\s*$", "", body).strip()

    if not body:
        body = f"Just a completely reasonable fix for {topic.lower() or 'an everyday problem'}."
    if "?" not in body:
        body = f"{body}\nWould you trust this upgrade or move out?"

    hash_line = " ".join(hashtags[:7]) if hashtags else "#Shorts #Trending #Viral #Comedy #3DAnimation"
    return f"{body}\n\n{hash_line}"[:4900]
