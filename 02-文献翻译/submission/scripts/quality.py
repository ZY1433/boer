"""Conservative translation-risk hints; no model calls and no semantic-proof claims.

Currently covers explicit English statistical-significance negation translated into
Chinese. A warning asks the executing agent to repair or inspect the exact aligned
sentence. No warning does not establish correct polarity, scope, or completeness.
"""
import re


NEGATED_SIGNIFICANCE = re.compile(
    r"\b(?:not\s+(?:statistically\s+)?significant(?:ly)?|"
    r"no\s+(?:statistically\s+)?significant)\b",
    re.IGNORECASE,
)
NON_PROSE = re.compile(
    r"```[\s\S]*?```|`[^`]*`|\$\$[\s\S]*?\$\$|"
    r"\$(?:\\.|[^$\n])+\$|\\\([\s\S]*?\\\)|\\\[[\s\S]*?\\\]"
)
# These contain a negative-looking character but assert/add a positive proposition.
POSITIVE_IDIOMS = re.compile(r"不仅|不僅|不但|不只|不止|非但|非常|无疑|無疑|无比|無比|无论|無論")
CHINESE_NEGATION = re.compile(r"不|未|无|無|没|沒|非|缺乏|尚缺|不足")
EN_STAT_CONTEXT = re.compile(r"\bstatistical(?:ly)?\b|\bsignificance\s+test\b", re.IGNORECASE)
EN_SIGNIFICANCE = re.compile(r"\bsignificant(?:ly)?\b|\bsignificance\b", re.IGNORECASE)
ZH_SIGNIFICANCE_TEXT = r"(?:(?:统计(?:学)?|統計(?:學)?)意义|(?:统计(?:学)?|統計(?:學)?)意義|(?:统计(?:学)?|統計(?:學)?)?(?:显著性?|顯著性?))"
ZH_SIGNIFICANCE = re.compile(ZH_SIGNIFICANCE_TEXT)
LABEL = r"(?:[A-Za-z][0-9]{0,3}|[0-9]{1,3})"
EN_GROUP = re.compile(
    r"\b(?:group|arm|cohort|sample|condition|method|batch|treatment)\s+"
    r"(?P<label>" + LABEL + r")(?![A-Za-z0-9_])", re.IGNORECASE)
ZH_GROUP_KIND = r"(?:样本|樣本|样品|樣品|条件|條件|方法|批次|处理|處理|队列|隊列|组|組)"
ZH_GROUP = re.compile(
    r"(?<![A-Za-z0-9_])(?:(?P<before>" + LABEL + r")\s*" + ZH_GROUP_KIND
    + r"|" + ZH_GROUP_KIND + r"\s*(?P<after>" + LABEL + r")(?![A-Za-z0-9_]))")
EN_CLAUSE = re.compile(r"[,;.!?]|\b(?:but|whereas|while|however)\b", re.IGNORECASE)
ZH_CLAUSE = re.compile(r"[，,；;。！？.!?]|但是|然而|(?<!不)但|而(?!且)")
EN_OTHER_NEGATION = re.compile(r"\b(?:not|no|never|without|cannot|failed|fails|fail)\b|n't\b", re.IGNORECASE)
EN_UNCERTAIN = re.compile(r"\b(?:may|might|could|possibly|perhaps|uncertain|unclear|whether)\b", re.IGNORECASE)
ZH_UNCERTAIN = re.compile(r"可能|或许|或許|也许|也許|是否|未必|不一定|尚待")
EN_NEGATIVE_RESULT = re.compile(
    NEGATED_SIGNIFICANCE.pattern
    + r"|\b(?:not\s+(?:reach|achieve|attain|show|demonstrate)|failed\s+to\s+(?:reach|achieve|attain))"
      r"\s+(?:statistical\s+)?significance\b", re.IGNORECASE)
ZH_NEGATIVE_RESULT = re.compile(
    r"(?:不(?:具有|具备|具備|具|存在|呈现|呈現|是)?|"
    r"未(?:能)?(?:达到|達到|达|達|显示|顯示|观察到|觀察到|见|見|呈现|呈現|满足|滿足|有|出现|出現)?|"
    r"(?:没有|沒有)(?:达到|達到|观察到|觀察到|显示|顯示)?|无|無|缺乏|并非|並非|非)\s*"
    + ZH_SIGNIFICANCE_TEXT
    + r"|" + ZH_SIGNIFICANCE_TEXT + r"(?:水平)?(?:不足|未达到|未達到)")


def _english_polarity(clause):
    text = re.sub(r"\bnot\s+only\b", " ", clause, flags=re.IGNORECASE)
    if EN_UNCERTAIN.search(text):
        return None
    cues = list(EN_SIGNIFICANCE.finditer(text))
    if not cues:
        # Only an explicit parallel copula can inherit the significance predicate.
        remainder = EN_GROUP.sub("", text).strip()
        return "negative" if re.fullmatch(r"(?:is|are|was|were)\s+not", remainder, re.IGNORECASE) else None
    if len(cues) != 1:
        return None
    negative = EN_NEGATIVE_RESULT.search(text)
    if negative:
        if EN_OTHER_NEGATION.search(text[:negative.start()] + text[negative.end():]):
            return None
        return "negative"
    return None if EN_OTHER_NEGATION.search(text) else "positive"


def _chinese_polarity(clause):
    text = POSITIVE_IDIOMS.sub(" ", clause)
    if ZH_UNCERTAIN.search(text):
        return None
    cues = list(ZH_SIGNIFICANCE.finditer(text))
    if not cues:
        remainder = ZH_GROUP.sub("", text).strip()
        return "negative" if re.fullmatch(r"(?:则|則|却|卻)?(?:没有|沒有|未达|未達|未达到|未達到)", remainder) else None
    if len(cues) != 1:
        return None
    negative = ZH_NEGATIVE_RESULT.search(text)
    if negative:
        if CHINESE_NEGATION.search(text[:negative.start()] + text[negative.end():]):
            return None
        return "negative"
    # A non-smoker or an unrelated local negation is not a negated result.
    return None if CHINESE_NEGATION.search(text) else "positive"


def _group_claims(text, chinese=False):
    """Only map unambiguous, explicitly named local claims; never infer coreference."""
    pattern, split, polarity = (ZH_GROUP, ZH_CLAUSE, _chinese_polarity) if chinese else (EN_GROUP, EN_CLAUSE, _english_polarity)
    all_labels = []
    for match in pattern.finditer(text):
        label = (match.group("before") or match.group("after")) if chinese else match.group("label")
        all_labels.append(label.upper())
    # Repeated identities can mean different outcomes/times. Do not collapse them.
    if len(set(all_labels)) < 2 or len(set(all_labels)) != len(all_labels):
        return None
    claims = {}
    for clause in split.split(text):
        clause = clause.strip()
        if not clause:
            continue
        matches = list(pattern.finditer(clause))
        value = polarity(clause)
        if not matches and value is None:
            continue
        if len(matches) != 1 or value is None:
            return None
        match = matches[0]
        label = (match.group("before") or match.group("after")) if chinese else match.group("label")
        claims[label.upper()] = {"polarity": value, "clause": clause}
    return claims if set(claims) == set(all_labels) else None


def _group_polarity_warnings(source, target, source_prose, target_prose, index):
    # Do not infer a statistical test merely from the everyday adjective significant.
    if not EN_STAT_CONTEXT.search(source_prose):
        return []
    source_claims = _group_claims(source_prose)
    target_claims = _group_claims(target_prose, chinese=True)
    if not source_claims or not target_claims or set(source_claims) != set(target_claims):
        return []
    warnings = []
    for label, expected in source_claims.items():
        actual = target_claims[label]
        if expected["polarity"] == actual["polarity"]:
            continue
        warnings.append({
            "code": "group_significance_polarity_suspect", "severity": "needs_review",
            "alignment_index": index, "group_id": label,
            "source_quote": source, "target_quote": target,
            "source_clause": expected["clause"], "target_clause": actual["clause"],
            "source_polarity": expected["polarity"], "target_polarity": actual["polarity"],
            "message": f"组标识 {label} 的统计显著性极性在对应局部分句中不一致；否定可能被归到另一组。",
            "suggestion": "按原组标识逐组核对显著／不显著的归属；允许调整句序，但不能把另一组的否定作为本组的译法依据。保留原变量、数值和限定条件。",
            "check_kind": "explicit_group_lexical_risk_hint_not_semantic_proof",
        })
    return warnings


def review_translation(alignment, target_language):
    """Return located warnings for already validated source/target quote pairs.

    The sentence-level rule is one-sided. The group rule additionally compares
    local polarities when distinct literal labels and statistical context match.
    It abstains on repeated/unknown identities, joint comparisons and ambiguity.
    Other language directions and arbitrary logical relations remain agent work.
    """
    if not isinstance(target_language, str) or not target_language.lower().replace("_", "-").startswith("zh"):
        return []
    warnings = []
    for index, pair in enumerate(alignment, 1):
        source, target = pair["source_quote"], pair["target_quote"]
        source_prose = NON_PROSE.sub(" ", source)
        target_prose = NON_PROSE.sub(" ", target)
        group_warnings = _group_polarity_warnings(source, target, source_prose, target_prose, index)
        if group_warnings:
            warnings.extend(group_warnings)
            continue
        cue = NEGATED_SIGNIFICANCE.search(source_prose)
        if cue is None:
            continue
        if not EN_STAT_CONTEXT.search(source_prose) and not ZH_SIGNIFICANCE.search(target_prose):
            continue
        # A literal quoted English label may legitimately retain its original cue.
        if NEGATED_SIGNIFICANCE.search(target_prose):
            continue
        if CHINESE_NEGATION.search(POSITIVE_IDIOMS.sub(" ", target_prose)):
            continue
        warnings.append({
            "code": "significance_negation_suspect",
            "severity": "needs_review",
            "alignment_index": index,
            "source_quote": source,
            "target_quote": target,
            "source_cue": cue.group(),
            "message": "原句明确否定显著性，当前译句未检出相应否定表达；可能反转了研究结论。",
            "suggestion": "回看本句否定的作用范围并修订译句，例如按原意使用“不显著”“未达到统计学显著性”或“未观察到显著差异”；不要改写数字、单位或推导原文未报告的结果。",
            "check_kind": "lexical_risk_hint_not_semantic_proof",
        })
    return warnings
