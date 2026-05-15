from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path


MEDIA_DIR_RE = re.compile(r"_(tweets_media|community_tweet_media|direct_messages_media|direct_messages_group_media|deleted_tweets_media|deleted_direct_messages_media|deleted_direct_messages_group_media)$")


@dataclass
class MediaIndex:
    # key: (media_kind, parent_id) -> list[file_paths]
    by_kind_and_parent: dict[tuple[str, str], list[str]]

    def get(self, kind: str, parent_id: str) -> list[str]:
        return self.by_kind_and_parent.get((kind, parent_id), [])


def build_media_index(root_dir: str) -> MediaIndex:
    """
    Build mapping from parent IDs (tweet id, message id) to media file paths.

    X media folders typically have filenames like:
    - tweets_media: <tweetId>-<token>.jpg/mp4
    - direct_messages_media: <messageId>-<token>.jpg/mp4
    """
    root = Path(root_dir)
    out: dict[tuple[str, str], list[str]] = {}

    for d in root.rglob("*"):
        if not d.is_dir():
            continue
        m = MEDIA_DIR_RE.search(d.name)
        if not m:
            continue
        kind = m.group(1)
        for f in d.iterdir():
            if not f.is_file():
                continue
            # parent id is prefix up to first '-' (README rule)
            name = f.name
            if "-" not in name:
                continue
            parent_id = name.split("-", 1)[0]
            out.setdefault((kind, parent_id), []).append(str(f))

    # stable ordering
    for k in list(out.keys()):
        out[k] = sorted(out[k])
    return MediaIndex(by_kind_and_parent=out)

