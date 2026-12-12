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


def _best_route(stages, cards, count, budget, required, coverage, force=None):
    # Keep only prior evidence and covered concerns that a future choice can use.
    # Without a budget find the shortest feasible route, regardless of audience score.
    states = {(0, 0, required, frozenset(), frozenset()): (0, ())}
    for mandatory, options, remaining_refs, needed, recurring in stages:
        forced = force in options
        choices = [force] if forced else options if mandatory else [None, *options]
        following = {}
        for key in choices:
            card = cards.get(key)
            for (pages, spent, pending, prior, covered), (score, route) in states.items():
                if card is not None:
                    if pages >= count or not prior.issuperset(card.get("requires", [])):
                        continue
                    floor = card["min_seconds"]
                    if budget is not None and spent + floor > budget:
                        continue
                    if budget is None:
                        score -= floor
                    elif coverage:
                        score += sum(coverage[t] for t in card["concerns"] if t not in covered)
                        covered = covered.union(card["concerns"])
                    else:
                        score += card["weight"]
                    prior = prior.union(card["refs"])
                    pending = pending.difference(card["refs"])
                    pages += 1
                    spent += floor
                    route = route + (key,)
                if not pending <= remaining_refs:
                    continue
                dest = (pages, spent if budget is not None else 0, pending, prior & needed, covered & recurring)
                if dest not in following or score > following[dest][0]:
                    following[dest] = (score, route)
        states = following
    return max(((score, -spent, route) for (pages, spent, *_), (score, route) in states.items()
                if pages == count), key=lambda item: item[:2], default=None)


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
    must_show = brief.get("must_show", [])
    if (not isinstance(must_show, list) or not all(isinstance(k, str) and k.strip() for k in must_show)
            or len(set(must_show)) != len(must_show)):
        raise ValueError("must_show needs distinct nonempty evidence IDs")
    required = frozenset(must_show)
    priority = brief.get("priority", "sum")
    if priority not in ("sum", "coverage"):
        raise ValueError("priority must be sum or coverage")
    cards, stages = {}, []
    earlier = set()
    for stage in brief["stages"]:
        if type(stage["required"]) is not bool or not stage["options"]:
            raise ValueError("each stage needs a required boolean and at least one option")
        options = []
        for card in stage["options"]:
            key = words(card["id"], "card id")
            if key in cards:
                raise ValueError(f"duplicate card {key}")
            integer(card["min_seconds"], key + ".min_seconds", 1)
            for field in ("claim", "why"):
                words(card[field], key + "." + field)
            for field in ("concerns", "refs"):
                values = card[field]
                if not isinstance(values, list) or not values or not all(isinstance(x, str) and x.strip() for x in values) or len(set(values)) != len(values):
                    raise ValueError(f"{key}.{field} needs distinct nonempty identifiers")
            if set(card["concerns"]) - focus.keys():
                raise ValueError(f"{key}: undeclared audience concern")
            needs = card.get("requires", [])
            if not isinstance(needs, list) or any(not isinstance(ref, str) or ref not in earlier for ref in needs):
                raise ValueError(f"{key}: requires must list evidence available on earlier stages")
            merit = sum(focus[tag] for tag in card["concerns"])
            cards[key] = {**card, "stage": words(stage["role"], "stage role"), "weight": merit}
            options.append(key)
        stages.append((stage["required"], options))
        earlier.update(ref for key in options for ref in cards[key]["refs"])
    remaining = needed = recurring = frozenset()
    for i in reversed(range(len(stages))):
        mandatory, options = stages[i]
        stages[i] = (mandatory, options, remaining, needed, recurring)
        remaining = remaining.union(*(required.intersection(cards[key]["refs"]) for key in options))
        needed = needed.union(*(cards[key].get("requires", []) for key in options))
        recurring = recurring.union(*(cards[key]["concerns"] for key in options))
    if required - remaining:
        raise ValueError(f"must_show evidence missing from candidate cards: {sorted(required - remaining)}")

    def solve(limit, force=None):
        return _best_route(stages, cards, count, limit, required, focus if priority == "coverage" else None, force)

    best = solve(budget)
    if best is None:
        shortest = solve(None)
        reason = (f"need at least {-shortest[0]} speaking seconds" if shortest else
                  f"check required stages, earlier prerequisites, page count and must_show {must_show}")
        raise ValueError(f"no selection fits {count} slides in {budget} speaking seconds: {reason}")
    score, neg_min, route = best
    minimum = -neg_min
    # Share the available rehearsal time proportionally, using integer seconds.
    allocations = [divmod(budget * cards[key]["min_seconds"], minimum) for key in route]
    seconds = [s for s, _ in allocations]
    for i in sorted(range(count), key=lambda i: -allocations[i][1])[:budget - sum(seconds)]:
        seconds[i] += 1
    selected = [{**cards[key], "page": i, "seconds": time}
                for i, (key, time) in enumerate(zip(route, seconds), 1)]
    seen, shown = set(), {}
    for card in selected:
        card["prerequisite_pages"] = {ref: shown[ref] for ref in card.get("requires", [])}
        card["new_concerns"] = [k for k in card["concerns"] if k not in seen]
        seen.update(card["concerns"])
        shown.update(dict.fromkeys(card["refs"], card["page"]))
    omitted = []
    for key, card in cards.items():
        if key in route:
            continue
        alternative = solve(budget, key)
        if alternative:
            merit, neg_seconds, other = alternative
            change = {"feasible": True, "replaces": [k for k in route if k not in other],
                      "adds": [k for k in other if k not in route], "minimum_seconds": -neg_seconds,
                      "weight_loss": score - merit}
        else:
            shortest = solve(None, key)
            change = {"feasible": False, "reason": "stage_or_evidence_conflict"}
            if shortest:
                change.update(reason="time", short_by_seconds=-shortest[0] - budget)
        omitted.append({**card, "alternative": change})
    return {"case_id": brief["case_id"], "audience": brief["audience"], "goal": brief["goal"],
            "focus": focus, "slide_count": count, "duration_seconds": total, "reserve_seconds": reserve,
            "speaking_seconds": budget, "must_show": must_show, "priority": priority, "selection_weight": score,
            "uncovered": [tag for tag in focus if tag not in seen], "selected": selected, "omitted": omitted}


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
