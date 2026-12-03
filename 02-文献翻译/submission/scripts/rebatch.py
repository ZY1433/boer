"""Plan lossless draft regrouping from the active index, never from stale history."""
import copy
from pathlib import Path
import uuid

import drafts


def assert_unchanged(watched, digest):
    for path, expected in watched.items():
        if not path.is_file() or digest(path.read_bytes()) != expected:
            raise ValueError(f"Rebatch conflict: {path.name} changed while packing; retry with the current drafts")


def plan(work, packet, batches, read_json, digest, quotes_cover):
    """Return active paths, new documents and read guards; no existing file is changed."""
    work = Path(work)
    fingerprint = packet["fingerprint"]
    watched, rows, current_files, current_groups = {}, {}, [], []
    draft_root = (work / "drafts" / fingerprint).resolve()
    if not draft_root.is_relative_to(work.resolve()):
        raise ValueError("Rebatch conflict: draft directory escapes the work directory")

    def read_snapshot(path):
        if not path.is_file():
            raise ValueError(f"Rebatch conflict: missing active draft/index {path}; restore it before packing")
        watched[path] = digest(path.read_bytes())
        value = read_json(path)
        assert_unchanged({path: watched[path]}, digest)
        return value

    index_path = work / "batch-index.json"
    if index_path.exists():
        index = read_snapshot(index_path)
        if not isinstance(index, dict):
            raise ValueError("Rebatch conflict: batch index must be an object")
        if index.get("fingerprint") == fingerprint and "draft_files" not in index:
            if not isinstance(index.get("files"), list) or (draft_root.exists() and any(draft_root.iterdir())):
                raise ValueError("Rebatch conflict: index omits existing editable drafts; restore draft_files before packing")
        # Pre-draft indexes contain only files. Initialize empty drafts without
        # interpreting legacy translation files as current editable work.
        if index.get("fingerprint") == fingerprint and "draft_files" in index:
            if read_snapshot(work / "packet.json") != packet:
                raise ValueError("Rebatch conflict: source packet or segment identity changed; no automatic migration")
            current_files = index.get("draft_files")
            if not isinstance(current_files, list):
                raise ValueError("Rebatch conflict: current index has no draft_files; recover its editable drafts explicitly")
            expected = {row["id"]: row for row in drafts.template(packet["segments"], fingerprint)["translations"]}
            sources = {segment["id"]: segment["protected_source"] for segment in packet["segments"]}
            for relative in current_files:
                if not isinstance(relative, str):
                    raise ValueError("Rebatch conflict: draft path must be a string")
                path = (work / relative).resolve()
                if not path.is_relative_to(draft_root):
                    raise ValueError("Rebatch conflict: active draft path escapes its fingerprint directory")
                data = read_snapshot(path)
                if (not isinstance(data, dict) or data.get("fingerprint") != fingerprint
                        or data.get("format") != drafts.FORMAT or not isinstance(data.get("translations"), list)):
                    raise ValueError(f"Rebatch conflict: invalid draft identity/format in {relative}")
                group = []
                for row in data["translations"]:
                    sid = row.get("id") if isinstance(row, dict) else None
                    if not isinstance(sid, str) or sid not in expected or sid in rows:
                        raise ValueError(f"Rebatch conflict: unknown or duplicate segment in {relative}")
                    original = expected[sid]
                    pairs = row.get("sentences")
                    if (any(row.get(key) != original[key] for key in ("source_hash", "location", "locks"))
                            or not isinstance(pairs, list)
                            or not all(isinstance(pair, dict) and isinstance(pair.get("source"), str)
                                       and isinstance(pair.get("target"), str) for pair in pairs)
                            or not quotes_cover(sources[sid], [pair["source"] for pair in pairs])
                            or any(sum(pair["source"].count(token) for pair in pairs) != 1 for token in original["locks"])):
                        raise ValueError(f"Rebatch conflict: original identity/sentences changed for {sid}; reconcile the draft explicitly")
                    rows[sid] = copy.deepcopy(row)
                    group.append(sid)
                current_groups.append(group)
            if set(rows) != set(expected):
                raise ValueError("Rebatch conflict: current drafts omit source segments; restore the missing rows")
            if current_groups == [[segment["id"] for segment in batch] for batch in batches]:
                return current_files, [], watched

    # A fresh generation prevents A -> B -> A from reopening an obsolete A draft.
    # A different fingerprint deliberately starts empty instead of migrating edits.
    generation = uuid.uuid4().hex
    files, documents = [], []
    for batch in batches:
        batch_key = digest([generation, [segment["id"] for segment in batch]])
        relative = f"drafts/{fingerprint}/{batch_key}.json"
        document = drafts.template(batch, fingerprint)
        document["translations"] = [copy.deepcopy(rows.get(row["id"], row)) for row in document["translations"]]
        files.append(relative)
        documents.append((work / relative, document))
    return files, documents, watched
