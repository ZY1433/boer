"""Select an ordered set of talk cards under the actual audience, time and page constraints."""
import argparse
import json
from pathlib import Path


def integer(value, label, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(f"{label} must be an integer >= {minimum}")
    return value


def words(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"missing {label}")
    return value.strip()


def select(brief):
    for key in ("audience", "goal"):
        words(brief[key], key)
    count = integer(brief["slide_count"], "slide_count", 1)
    total = integer(brief["duration_seconds"], "duration_seconds", 1)
    reserve = integer(brief.get("reserve_seconds", 0), "reserve_seconds")
    budget = total - reserve
    focus = brief["focus"]
    if not isinstance(focus, dict) or not focus:
        raise ValueError("supply audience concerns and their relative weights in focus")
    for key, value in focus.items():
        words(key, "concern")
        integer(value, key)
    cards = {}
    # For each feasible (pages, minimum seconds), retain its best ordered route.
    states = {(0, 0): (0, ())}
    for stage in brief["stages"]:
        if type(stage["required"]) is not bool or not stage["options"]:
            raise ValueError("each stage needs a required boolean and at least one option")
        next_states = {} if stage["required"] else states.copy()
        for card in stage["options"]:
            key = words(card["id"], "card id")
            if key in cards:
                raise ValueError(f"duplicate card {key}")
            floor = integer(card["min_seconds"], key + ".min_seconds", 1)
            for field in ("claim", "why"):
                words(card[field], key + "." + field)
            for field in ("concerns", "refs"):
                values = card[field]
                if not isinstance(values, list) or not values or not all(isinstance(x, str) and x.strip() for x in values) or len(set(values)) != len(values):
                    raise ValueError(f"{key}.{field} needs distinct nonempty identifiers")
            if set(card["concerns"]) - focus.keys():
                raise ValueError(f"{key}: undeclared audience concern")
            merit = sum(focus[tag] for tag in card["concerns"])
            cards[key] = {**card, "stage": words(stage["role"], "stage role"), "weight": merit}
            for (pages, spent), (score, route) in states.items():
                dest = (pages + 1, spent + floor)
                if dest[0] > count or dest[1] > budget:
                    continue
                if dest not in next_states or score + merit > next_states[dest][0]:
                    next_states[dest] = (score + merit, route + (key,))
        states = next_states
    feasible = [(score, -spent, route) for (pages, spent), (score, route) in states.items() if pages == count]
    if not feasible:
        raise ValueError(f"no selection fits {count} slides in {budget} speaking seconds with the required stages")
    _, neg_min, route = max(feasible, key=lambda item: item[:2])
    minimum = -neg_min
    # Share the available rehearsal time proportionally, using integer seconds.
    allocations = [divmod(budget * cards[key]["min_seconds"], minimum) for key in route]
    seconds = [s for s, _ in allocations]
    for i in sorted(range(count), key=lambda i: -allocations[i][1])[:budget - sum(seconds)]:
        seconds[i] += 1
    selected = [{**cards[key], "page": i, "seconds": time}
                for i, (key, time) in enumerate(zip(route, seconds), 1)]
    return {"case_id": brief["case_id"], "audience": brief["audience"], "goal": brief["goal"],
            "focus": focus, "slide_count": count, "duration_seconds": total, "reserve_seconds": reserve,
            "speaking_seconds": budget, "selected": selected,
            "omitted": [card for key, card in cards.items() if key not in route]}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("brief", type=Path)
    cli.add_argument("--out", required=True, type=Path)
    args = cli.parse_args()
    try:
        result = select(json.loads(args.brief.read_text(encoding="utf-8-sig")))
    except (ValueError, KeyError, TypeError) as exc:
        cli.exit(1, f"selection: {exc}\n")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
