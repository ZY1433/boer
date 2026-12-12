"""Turn a reviewed set of source cues into a short Chinese talk about a paired study."""
from comparisons import comparison
from selection import integer, words
from sources import index, resolve_excerpts


def make_study(case, config, base):
    """Use the existing planner, original template slots and source verification."""
    task = config["study"]
    sources = {k: base/v for k, v in config["sources"].items()}
    cues = {}

    def annotate(name, refs, label=None):
        if not isinstance(refs, list) or len(refs) not in (2, 3):
            raise ValueError(f"{name}: supply two facts and optionally one extra oral explanation")
        ids = []
        for n, ref in enumerate(refs):
            key = f"{name}{n+1}"
            if isinstance(ref, list) and len(ref)==2:
                ref = {"source":ref[0], "find":ref[1]}
            if not isinstance(ref, dict) or not ("find" in ref or "quote" in ref):
                raise ValueError(f"{name}: expected [source, cue] or a source address")
            cues[key] = {"label":label or name, **ref}
            ids.append(key)
        return ids

    control = annotate("设计", task["control"])
    scope = annotate("边界", task["limits"])
    topics = task["topics"]
    weights = case.get("focus", task.get("focus"))
    if (not topics or not weights or set(weights) != set(topics)
            or any(k in ("对照","分条件读表","适用范围","核心","数值细读") or k.startswith("补充·") for k in topics)):
        raise ValueError("give every topic a matching audience weight in focus")
    ranking = sorted(topics, key=lambda k: -integer(weights[k], k))
    if len(ranking) > 1 and weights[ranking[0]] == weights[ranking[1]]:
        raise ValueError("identify one primary decision in focus")
    primary = topics[ranking[0]]
    followups = []
    for n, name in enumerate(ranking):
        topic = topics[name]
        if topic["when"] not in ("before","after"):
            raise ValueError("topic.when tells whether to discuss it before or after the result")
        followups.append((name, topic, annotate(f"追问{n+1}_", topic["facts"], name)))

    measure = dict(task["measure"])
    sid = measure["source"]
    data = index(sources[sid])
    if data["unit"] == "record":
        table = data["records"]
        if (len(table)<3 or not table[0] or any(len(r)!=len(table[0]) for r in table)):
            raise ValueError("provide a rectangular table with a header and multiple conditions")
        measure.setdefault("row_key", table[0][0])
        measure.setdefault("rows", [r[0] for r in table[1:]])
        measure.setdefault("columns", table[0][1:])
        cues["表头"] = {"source":sid, "at":1, "label":measure["metric"], "quote":" | ".join(table[0])}
    else:
        cues["表头"] = {"source":sid, "at":measure["at"], "label":measure["metric"], **measure.pop("caption")}
    measure.setdefault("across","rows")
    measure.update(metric_ref="表头", lang="zh")
    resolve_excerpts(cues, sources)
    observed = comparison(measure, {sid:data}, cues)

    def quote(key):
        return " ".join(cues[key]["quote"].split())

    def sentence(key):
        s = quote(key)
        return s if s.endswith(("。","？","！",".","?","!")) else s+"。"

    # Only the first two items are projected. The third stays available as an answer
    # even when its longer speaking variant no longer fits.
    stages, qa = [], []
    focus = {name: value*10 for name,value in weights.items()}
    focus["核心"] = 1
    title_pt = config.get("title_pt",26)
    body_pt = config.get("body_pt",21)

    def stage(key, role, refs, title, spoken, bridge, why, concern="核心", prior=None, required=True):
        card = {"id":key,"claim":title,"refs":refs[:2],"why":why,"concerns":[concern],
                "requires":prior or [],"title_pt":title_pt,"body_pt":body_pt,
                "lines":[{"extract":ref} for ref in refs[:2]],"transition":bridge,
                "spoken":spoken,"pause_seconds":1}
        if key == "design":
            a, b = observed["labels"]
            card["refs"] = [*card["refs"],"表头"]
            card["lines"].insert(0,{"text":f"{measure['metric']} · {a} 与 {b}","refs":["表头"]})
        options = [card]
        if len(refs)==3:
            tag = f"补充·{role}"
            focus[tag] = 1
            options.append({**card,"id":key+"_detail","why":why+" 补充原始记录。",
                            "concerns":[concern,tag],
                            "spoken":{"text":spoken+sentence(refs[2]),"refs":refs}})
        stages.append({"role":role,"required":required,"options":options})

    goal = words(case.get("goal",task.get("goal")), "decision question")
    metric = measure["metric"]
    stage("design","对照",control,goal,
          f"先在同一条件下比较{metric}，再看换个条件是否还成立。","先看对照。",
          "界定本场要回答的问题，展示设计与读数口径。")
    qa.append({"about":control[0],"question":"哪些条件决定了两组能否直接对照？","status":"supported",
               "answer":{"text":"".join(map(sentence,control)),"refs":control}})

    # With a spare page the top decision belongs in the talk. A lower-ranked
    # concern must not replace it merely because its explanation is shorter.
    main_required = integer(case.get("slide_count",task.get("slide_count")),"slide_count",3) >= 4

    def add_topics(when):
        for n, (name, item, refs) in enumerate(followups):
            if item["when"] != when:
                continue
            question = words(item["question"], "audience question")
            before = when=="before"
            reason = words(item["reason"],"a brief interpretation grounded in these facts")
            status = item["status"]
            stage(f"topic{n+1}",name,refs,question,reason,
                  "再看实测差值。" if before else "现在回到决策。",
                  "回应"+question, name, control[:2] if before else ["result"],main_required and n==0)
            options = stages[-1]["options"]
            short = item.get("short_reason")
            if not short and status=="unknown":
                short = f"只看{metric}还无法判断。"
            if short:
                # The full reasoning stays in notes and in the answer even when
                # it cannot be delivered within the speaking budget.
                tag = f"详答·{name}"
                focus[tag] = 1
                quick = {**options[0],"id":f"topic{n+1}_short","spoken":short,
                         "why":"保留核心追问，完整解释移至备答。"}
                for option in options:
                    option["concerns"] = [*option["concerns"], tag]
                options.append(quick)
            support = refs + ([scope[1]] if status!="supported" else [])
            for option in options:
                option["strength"] = {"kind":"interpretation" if status=="supported" else "unresolved",
                                      "text":reason,"refs":support}
                if status!="supported":
                    if scope[1] not in option["refs"]:
                        option["lines"] = [*option["lines"],{"extract":scope[1]}]
                        option["refs"] = [*option["refs"],scope[1]]
            qa.append({"about":"result","question":question,"status":status,
                       "answer":{"text":reason.rstrip("。")+"。"+"".join(map(sentence,refs)),"refs":support},
                       **({"missing":sentence(scope[1])} if status!="supported" else {})})

    add_topics("before")
    stages.append({"role":"分条件读表","required":True,"options":[
        {"id":"contrast","comparison":"result","requires":control[:2],"concerns":["核心"],
         "title_pt":title_pt,"body_pt":config.get("table_pt",18),
         "pause_seconds":task.get("read_seconds",4),"transition":"这能支持什么判断？",
         "strength":{"kind":"computed","text":"逐项用后列减前列，仅比较所列条件。","refs":["result"]},
         "why":"同屏保留对照读数和可能的反例，避免把不同条件混成一个结果。"}]})
    if "walkthrough" in observed["forms"]:
        focus["数值细读"] = 2
        options = stages[-1]["options"]
        options.append({**options[0], "id":"contrast_detail","concerns":["核心","数值细读"],
                        "spoken":{"comparison":"result","form":"walkthrough"},
                        "why":"用同一参照组讲清两处相反的差值。"})
    qa.insert(1,{"about":"result","question":{"comparison":"result"},"status":"supported",
                 "answer":{"comparison":"result"}})
    add_topics("after")
    action = words(primary["action"],"a recommendation for this audience")
    stage("limits","适用范围",scope,action,
          f"表中能直接核对的是{metric}。要扩大适用范围，还需另做验证。","欢迎追问。",
          "把样本和缺失的证据留在主讲。",prior=["result"])
    for card in stages[-1]["options"]:
        card["strength"] = {"kind":"interpretation","text":action,"refs":["result",*scope[:2]]}
    qa.append({"about":"result","question":goal,"status":"limited",
               "answer":{"text":"建议："+action.rstrip("。")+"。"+sentence(scope[0]),"refs":["result",*scope]},
               "missing":sentence(scope[1])+(" "+sentence(scope[2]) if len(scope)>2 else "")})

    pace = task.get("pace", {"words_per_min":115,"han_chars_per_min":210})
    margin = integer(task.get("buffer_seconds",3),"buffer_seconds")
    brief = {k:task[k] for k in ("slide_count","duration_seconds","reserve_seconds","audience") if k in task}
    brief.update(goal=goal,priority="coverage",pace=pace,buffer_seconds=margin,
                 stages=stages,must_show=[*control[:2],"result",*scope[:2]],focus=focus)
    return {**{k:v for k,v in config.items() if k!="study"},
            "brief":brief,"comparisons":{"result":measure},"qa":qa,"evidence":cues,
            "uncertainty":[sentence(scope[1]),*config.get("uncertainty",[])],
            "changes":[*config.get("changes",[]),"按听众与时间重新选材，原表分条件重算，补充材料保留在备答。"]}
