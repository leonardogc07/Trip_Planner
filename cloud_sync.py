"""
cloud_sync.py — optional GitHub-backed persistence for trips.db.

Why this exists
----------------
Streamlit Community Cloud's filesystem is NOT persistent across a
redeploy or a reboot of a sleeping app — it re-clones your GitHub repo
fresh each time, so a local SQLite file written at runtime is lost the
next time the app restarts. There's no attached database on the free
tier, so the pragmatic fix (good enough for a small-group trip planner)
is: treat the GitHub repo itself as the durable store. After every
write, push the current trips.db up to a file in the repo via the
GitHub Contents API. On startup, pull the latest committed copy down
before opening it.

This is a backup/restore mechanism, not a live multi-writer database —
SQLite is still the thing actually being queried while the app runs.
For a handful of people planning a trip together this is a reasonable
trade-off; it is NOT meant to scale to many concurrent heavy writers
(see the race-condition note on `push_db`).

Note on photos: the whole trips.db is re-uploaded on every push, so
attaching photos to events (see image_utils.py) makes each push bigger
and slower than a text-only trip. `push_db` debounces automatic pushes
(see `_MIN_PUSH_INTERVAL_SECONDS`) so a burst of quick edits — like
adding several photos in a row — doesn't fire a full re-upload for each
one; the "Back up now" button in the UI always forces a real push
regardless.

Setup
-----
1. Create a (private is fine) GitHub repo to hold the data file — it
   can be the same repo the app is deployed from, or a separate one.
2. Create a GitHub Personal Access Token with `contents:write` on that
   repo (a fine-grained PAT scoped to just that repo is safest).
3. In Streamlit Cloud, add this to your app's Secrets:

    [github]
    token = "ghp_xxx..."
    repo = "your-username/your-data-repo"
    branch = "main"
    path = "data/trips.db"

If `st.secrets["github"]` isn't configured, every function in this
module is a safe no-op — the app still runs fine on local SQLite only,
it just won't survive a redeploy on Streamlit Cloud.
"""

import base64
import logging
import time

logger = logging.getLogger(__name__)

_TIMEOUT = 12
_MIN_PUSH_INTERVAL_SECONDS = 5
_last_push_monotonic = 0.0


def _config():
    """Return (token, repo, branch, path) from st.secrets, or None if unset."""
    try:
        import streamlit as st
        gh = st.secrets["github"]
        token = gh["token"]
        repo = gh["repo"]
        branch = gh.get("branch", "main")
        path = gh.get("path", "trips.db")
        if not token or not repo:
            return None
        return token, repo, branch, path
    except Exception:
        # Streamlit not available, secrets not configured, or key missing —
        # all treated the same: cloud backup is simply off.
        return None


def enabled() -> bool:
    return _config() is not None


def _headers(token):
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def pull_db(local_path) -> bool:
    """
    Download the latest committed trips.db from GitHub and overwrite
    `local_path` with it. Returns True if a remote copy was restored,
    False if cloud backup isn't configured, there's no remote file yet
    (first-ever run), or the request failed.
    """
    cfg = _config()
    if not cfg:
        return False
    token, repo, branch, path = cfg

    try:
        import requests
    except ImportError:
        logger.warning("cloud_sync: 'requests' not installed; skipping pull.")
        return False

    url = f"https://api.github.com/repos/{repo}/contents/{path}"
    try:
        resp = requests.get(url, headers=_headers(token), params={"ref": branch}, timeout=_TIMEOUT)
    except Exception as exc:
        logger.warning("cloud_sync: pull failed (%s)", exc)
        return False

    if resp.status_code == 404:
        return False  # no backup exists yet — normal on first deploy
    if resp.status_code != 200:
        logger.warning("cloud_sync: pull returned %s: %s", resp.status_code, resp.text[:300])
        return False

    try:
        content_b64 = resp.json()["content"]
        raw = base64.b64decode(content_b64)
    except Exception as exc:
        logger.warning("cloud_sync: pull decode failed (%s)", exc)
        return False

    with open(local_path, "wb") as f:
        f.write(raw)
    return True


def push_db(local_path, message: str = "Update trip data", force: bool = False) -> bool:
    """
    Upload the current local trips.db to GitHub, creating or updating
    the file in the repo. Returns True on success (including a
    debounced no-op — see below; there was nothing wrong, it just
    didn't need a fresh upload yet).

    Debouncing: automatic pushes (force=False, the default — this is
    what db.py's write functions all use) are skipped if the last
    successful push was under `_MIN_PUSH_INTERVAL_SECONDS` ago. This
    only affects the *backup* cadence, never the live app — everyone's
    view of the trip always reads the current local SQLite file
    directly, regardless of backup timing. Pass force=True (the UI's
    "Back up now" button does this) to always push immediately.

    Concurrency note: this does a get-sha -> put dance, which is not
    atomic. Two pushes racing within the same second or two could hit
    a 409 (stale sha); we retry once after re-fetching the sha, then
    give up quietly. Local data is never lost by a failed push — only
    the *backup* is stale until the next successful write triggers
    another push.
    """
    global _last_push_monotonic

    cfg = _config()
    if not cfg:
        return False

    if not force and (time.monotonic() - _last_push_monotonic) < _MIN_PUSH_INTERVAL_SECONDS:
        return True

    token, repo, branch, path = cfg

    try:
        import requests
    except ImportError:
        logger.warning("cloud_sync: 'requests' not installed; skipping push.")
        return False

    url = f"https://api.github.com/repos/{repo}/contents/{path}"
    headers = _headers(token)

    try:
        with open(local_path, "rb") as f:
            content_b64 = base64.b64encode(f.read()).decode("ascii")
    except FileNotFoundError:
        return False

    for attempt in range(2):
        sha = None
        try:
            get_resp = requests.get(url, headers=headers, params={"ref": branch}, timeout=_TIMEOUT)
            if get_resp.status_code == 200:
                sha = get_resp.json().get("sha")
        except Exception as exc:
            logger.warning("cloud_sync: sha lookup failed (%s)", exc)

        payload = {"message": message, "content": content_b64, "branch": branch}
        if sha:
            payload["sha"] = sha

        try:
            put_resp = requests.put(url, headers=headers, json=payload, timeout=_TIMEOUT)
        except Exception as exc:
            logger.warning("cloud_sync: push failed (%s)", exc)
            return False

        if put_resp.status_code in (200, 201):
            _last_push_monotonic = time.monotonic()
            return True
        if put_resp.status_code == 409 and attempt == 0:
            continue  # sha changed under us — retry once with a fresh sha
        logger.warning("cloud_sync: push returned %s: %s", put_resp.status_code, put_resp.text[:300])
        return False

    return False


def last_backup_ok_flag(value=None):
    """
    Tiny helper the UI can use to remember (within the running process)
    whether the most recent push succeeded, without importing streamlit
    directly into db.py. Call with no args to read, with a bool to set.
    """
    if value is not None:
        last_backup_ok_flag._state = value
    return getattr(last_backup_ok_flag, "_state", None)
