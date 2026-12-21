#!/usr/bin/env python3
"""Refresh data/stats.json with current YouTube and Instagram numbers.

Run daily by .github/workflows/stats.yml. Standard library only.

  YT_API_KEY  YouTube Data API v3 key (Google Cloud console). Optional.
  YT_HANDLE   channel handle, default "rustedfriend".
  IG_TOKEN    Instagram access token for the Creator/Business account.
              Optional. Either an Instagram Login token (IG...) or a
              Meta app token from Unified Login (EAA...).

A platform whose secret is missing (or whose call fails) keeps the
number already in stats.json, so you can still edit it by hand.

YouTube's public API only gives lifetime views, so "views in the last
30 days" is worked out from daily snapshots: today's total minus the
total 30 days ago. Until 30 days of snapshots exist, it starts from the
Studio figure in views_30d_seed and adds every view since then.
"""
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

PATH = os.path.join(os.path.dirname(__file__), "..", "data", "stats.json")
KEEP_DAYS = 120


def get_json(url, secret=None):
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        # Surface the API's own error text (never the secret) in the log.
        body = e.read().decode("utf-8", "replace")[:500]
        if secret:
            body = body.replace(secret, "***")
        raise RuntimeError(f"HTTP {e.code}: {body}") from None


def upsert(history, day, entry):
    history[:] = [h for h in history if h["date"] != day]
    history.append({"date": day, **entry})
    history.sort(key=lambda h: h["date"])
    cutoff = (dt.date.fromisoformat(day) - dt.timedelta(days=KEEP_DAYS)).isoformat()
    history[:] = [h for h in history if h["date"] >= cutoff]


def update_youtube(yt, today):
    key = os.environ.get("YT_API_KEY")
    if not key:
        print("YouTube: no YT_API_KEY, keeping current numbers")
        return False
    handle = os.environ.get("YT_HANDLE", "rustedfriend")
    q = urllib.parse.urlencode({"part": "statistics", "forHandle": handle, "key": key})
    data = get_json(f"https://www.googleapis.com/youtube/v3/channels?{q}", key)
    items = data.get("items") or []
    if not items:
        print(f"YouTube: no channel found for @{handle}", file=sys.stderr)
        return False
    st = items[0]["statistics"]
    total = int(st.get("viewCount", 0))
    yt["total_views"] = total
    if not st.get("hiddenSubscriberCount"):
        yt["subscribers"] = int(st.get("subscriberCount", 0))

    month_ago = (dt.date.fromisoformat(today) - dt.timedelta(days=30)).isoformat()
    older = [h for h in yt.get("history", []) if h["date"] <= month_ago and "total_views" in h]
    seed = yt.get("views_30d_seed")
    if older:
        views30 = total - older[-1]["total_views"]
    elif seed:
        views30 = seed["views_30d"] + (total - seed["total_views"])
    else:
        views30 = yt.get("views_30d", 0)
    yt["views_30d"] = max(0, views30)
    yt["source"] = "youtube-api"
    upsert(yt.setdefault("history", []), today, {"total_views": total, "views_30d": yt["views_30d"]})
    print(f"YouTube: {total} total views, ~{yt['views_30d']} in 30 days")
    return True


def update_instagram(ig, today):
    token = os.environ.get("IG_TOKEN")
    if not token:
        print("Instagram: no IG_TOKEN, keeping current number")
        upsert(ig.setdefault("history", []), today, {"followers": ig["followers"]})
        return False
    if token.startswith("EAA"):
        # Meta-app token (Unified Login, or Facebook Login via a Page).
        fb = "https://graph.facebook.com/v26.0"
        followers = None
        try:
            q = urllib.parse.urlencode({"fields": "id,username", "access_token": token})
            accts = get_json(f"{fb}/me/assigned_instagram_accounts?{q}", token).get("data", [])
            if accts:
                q = urllib.parse.urlencode({"fields": "followers_count", "access_token": token})
                followers = get_json(f"{fb}/{accts[0]['id']}?{q}", token)["followers_count"]
        except RuntimeError as e:
            print(f"Instagram: unified lookup failed ({e}), trying Pages", file=sys.stderr)
        if followers is None:
            q = urllib.parse.urlencode({
                "fields": "instagram_business_account{username,followers_count}",
                "access_token": token})
            pages = get_json(f"{fb}/me/accounts?{q}", token)
            linked = [p["instagram_business_account"] for p in pages.get("data", [])
                      if "instagram_business_account" in p]
            if not linked:
                raise RuntimeError("token reaches no Instagram account (unified or via a Page)")
            followers = linked[0]["followers_count"]
    else:
        q = urllib.parse.urlencode({"fields": "followers_count", "access_token": token})
        followers = get_json(f"https://graph.instagram.com/me?{q}", token)["followers_count"]
    ig["followers"] = int(followers)
    ig["source"] = "instagram-api"
    upsert(ig.setdefault("history", []), today, {"followers": ig["followers"]})
    print(f"Instagram: {ig['followers']} followers")
    return True


def main():
    with open(PATH, encoding="utf-8") as f:
        stats = json.load(f)
    now = dt.datetime.now(dt.timezone.utc)
    today = now.date().isoformat()
    for name, fn in (("youtube", update_youtube), ("instagram", update_instagram)):
        try:
            fn(stats[name], today)
        except Exception as e:  # keep the other platform's update
            print(f"{name}: update failed: {e}", file=sys.stderr)
    stats["updated"] = now.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=2, ensure_ascii=False)
        f.write("\n")


if __name__ == "__main__":
    main()
