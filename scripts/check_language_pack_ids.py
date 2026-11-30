#!/usr/bin/env python3
"""Reject duplicate GMNotes.id values across top-level bags in a Chinese language pack.

A language pack is built from a set of top-level bags (campaigns, scenarios,
guides). The same card may legitimately appear several times *inside* one bag,
for example when a campaign reuses an encounter set across scenarios. It must
not appear in two different top-level bags, because the mod replaces cards by
GMNotes.id and the two copies can silently overwrite each other. That is how
zh-TW copies of Innsmouth and Dunwich cards ended up replacing the zh-CN cards
inside the Simplified Chinese - Campaigns pack.

The check is currently scoped to Chinese language packs, where the failure mode
is a Simplified/Traditional script mix. Other language packs have pre-existing
duplicates that need their own baseline before they can be enforced.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ALLOWLIST = Path(__file__).resolve().parent / "language_pack_id_allowlist.json"
CHINESE_PACK_MARKERS = ("Simplified Chinese", "Traditional Chinese")
MAX_DETAILS = 50


def load_json(path: Path) -> object:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def read_gmnotes_id(card: object) -> str | None:
    if not isinstance(card, dict):
        return None
    gmnotes = card.get("GMNotes")
    if isinstance(gmnotes, str):
        gmnotes = gmnotes.strip()
        if not gmnotes:
            return None
        try:
            gmnotes = json.loads(gmnotes)
        except json.JSONDecodeError:
            return None
    if not isinstance(gmnotes, dict):
        return None
    card_id = gmnotes.get("id")
    if card_id is None or card_id == "":
        return None
    return str(card_id)


def find_pack_folder(pack_dir: Path) -> Path:
    """Resolve the folder that holds a pack's top-level bags."""
    main_files = sorted(pack_dir.glob("*.json"))
    if not main_files:
        raise RuntimeError(f"no main JSON found in {pack_dir}")
    main = load_json(main_files[0])
    if isinstance(main, dict):
        folder_name = main.get("ContainedObjects_path")
        if folder_name:
            folder = pack_dir / folder_name
            if folder.is_dir():
                return folder
    folders = [entry for entry in pack_dir.iterdir() if entry.is_dir()]
    if len(folders) != 1:
        raise RuntimeError(
            f"cannot resolve pack folder for {pack_dir}; "
            f"ContainedObjects_path missing and found {len(folders)} directories"
        )
    return folders[0]


def collect_ids(pack_folder: Path) -> dict[str, dict[str, set[str]]]:
    """Return {card_id: {top_level_bag: {nicknames}}} for one pack."""
    ids: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for card_file in sorted(pack_folder.rglob("*.json")):
        try:
            card = load_json(card_file)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"invalid JSON in {card_file}: {exc}") from exc
        card_id = read_gmnotes_id(card)
        if not card_id:
            continue
        relative = card_file.relative_to(pack_folder)
        bag = relative.parts[0]
        if bag.endswith(".json") and len(relative.parts) == 1:
            bag = bag[:-5]
        nickname = ""
        if isinstance(card, dict):
            nickname = str(card.get("Nickname") or "").strip()
        ids[card_id][bag].add(nickname)
    return ids


def load_allowlist(path: Path) -> dict[str, set[str]]:
    if not path.exists():
        return {}
    data = load_json(path)
    if not isinstance(data, dict):
        raise RuntimeError(f"allowlist must be a JSON object: {path}")
    return {
        pack: {str(card_id) for card_id in entries}
        for pack, entries in data.items()
        if not pack.startswith("_") and isinstance(entries, list)
    }


def check_pack(pack_dir: Path, allowed: set[str]) -> tuple[list[str], list[str], int]:
    errors: list[str] = []
    warnings: list[str] = []
    checked_ids = 0
    pack_folder = find_pack_folder(pack_dir)
    by_id = collect_ids(pack_folder)
    seen_allowed: set[str] = set()

    for card_id, bags in sorted(by_id.items()):
        checked_ids += 1
        if len(bags) < 2:
            continue
        if card_id in allowed:
            seen_allowed.add(card_id)
            continue
        details = []
        for bag, nicknames in sorted(bags.items()):
            label = ", ".join(sorted(name for name in nicknames if name)) or "no Nickname"
            details.append(f"{bag} ({label})")
        errors.append(f"  GMNotes.id {card_id}: " + " | ".join(details))

    for stale in sorted(allowed - seen_allowed):
        warnings.append(f"  allowlist entry {stale} is no longer a cross-bag duplicate")

    return errors, warnings, checked_ids


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT, help="repository root")
    parser.add_argument(
        "--allowlist", type=Path, default=DEFAULT_ALLOWLIST, help="known exceptions"
    )
    args = parser.parse_args()

    language_dir = args.root / "decomposed" / "language-pack"
    if not language_dir.is_dir():
        print(f"ERROR: {language_dir} does not exist", file=sys.stderr)
        return 2

    allowlist = load_allowlist(args.allowlist)
    total_errors: list[str] = []
    total_checked = 0

    for pack_dir in sorted(entry for entry in language_dir.iterdir() if entry.is_dir()):
        if not any(marker in pack_dir.name for marker in CHINESE_PACK_MARKERS):
            continue
        total_checked += 1
        errors, warnings, checked_ids = check_pack(
            pack_dir, allowlist.get(pack_dir.name, set())
        )
        if errors or warnings:
            print(f"{pack_dir.name}: {len(errors)} new duplicate id(s), {checked_ids} ids scanned")
            for line in errors[:MAX_DETAILS]:
                print(line)
            if len(errors) > MAX_DETAILS:
                print(f"  ... and {len(errors) - MAX_DETAILS} more")
            for line in warnings:
                print(f"WARN{line}")
        total_errors.extend(f"{pack_dir.name}: {line.strip()}" for line in errors)

    if total_errors:
        print(
            f"\nFAILED: {len(total_errors)} duplicate GMNotes.id value(s) "
            f"across {total_checked} Chinese language pack(s).",
            file=sys.stderr,
        )
        print(
            "Move the duplicate card to the matching language pack, remove it, "
            "or add a reviewed exception to scripts/language_pack_id_allowlist.json.",
            file=sys.stderr,
        )
        return 1

    print(
        f"OK: {total_checked} Chinese language pack(s) checked, "
        "no unexpected duplicate GMNotes.id across top-level bags."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
