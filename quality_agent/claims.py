"""数字守卫：模型可以写话，但不能写出证据里没有的数字。

报告的表格和结论一直由程序渲染，所以「报告」本身是安全的；危险的是模型自由
生成的那段话——它很容易写出「良率下降到 78.3%」这种看起来很专业、但证据里
根本没有的数字。这里做一件很便宜的事：

1. 把模型文本切成句子；
2. 抽出每个数字/百分比；
3. 逐个到证据里找（容差 0.05 或 1%，取大者）；
4. **任何一句话里出现找不到出处的数字，整句删除**；
5. 如果一半以上都被删掉，整段丢弃，回退到程序模板。

成本是一次正则 + 一次遍历，收益是「AI 说的每个数字都能点回那条 SQL」。
"""
from __future__ import annotations

import json
import re

# 带千分位的整数、小数、以及可选的单位
_NUMBER = re.compile(r"(?<![\d.])(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?\s*(%|个百分点|pp|件|条|天|次|小时|h)?")
_SENTENCE = re.compile(r"[^。；\n]+[。；]?")

# 这些词后面跟着的数字是口语/序数，不当成数据断言
_SAFE_SMALL = 12


def _evidence_numbers(evidence) -> list[float]:
    values: list[float] = []

    def walk(node):
        if isinstance(node, bool) or node is None:
            return
        if isinstance(node, (int, float)):
            values.append(float(node))
            return
        if isinstance(node, str):
            for match in _NUMBER.finditer(node):
                try:
                    values.append(float(match.group(1).replace(",", "")))
                except ValueError:
                    continue
            return
        if isinstance(node, dict):
            for item in node.values():
                walk(item)
        elif isinstance(node, (list, tuple)):
            for item in node:
                walk(item)

    walk(evidence)
    return values


def _supported(value: float, values: list[float]) -> bool:
    for candidate in values:
        for reference in (candidate, abs(candidate), candidate * 100, abs(candidate) * 100):
            if abs(value - reference) <= max(0.05, abs(reference) * 0.01):
                return True
    return False


def guard(text: str, evidence, *, max_chars: int = 600) -> tuple[str, list[str]]:
    """返回 (通过校验的文本, 被丢弃的数字)。文本为空表示整段不可信。"""
    text = (text or "").strip()
    if not text:
        return "", []
    values = _evidence_numbers(evidence)
    kept: list[str] = []
    rejected: list[str] = []
    total = 0
    for sentence in _SENTENCE.findall(text):
        sentence = sentence.strip()
        if not sentence:
            continue
        total += 1
        numbers = []
        for match in _NUMBER.finditer(sentence):
            raw = match.group(1).replace(",", "")
            decimals = match.group(2)
            try:
                value = float(raw + (f".{decimals}" if decimals else ""))
            except ValueError:
                continue
            if decimals is None and value <= _SAFE_SMALL and not match.group(3):
                continue          # 「连续 3 天」「两条」这类口语数字不校验
            numbers.append((value, match.group(0).strip()))
        bad = [token for value, token in numbers if not _supported(value, values)]
        if bad:
            rejected.extend(bad)
            continue
        kept.append(sentence)
    if not kept or len(kept) * 2 < total:
        return "", rejected
    body = "".join(kept).strip()
    if len(body) > max_chars:
        body = body[:max_chars].rstrip() + "…"
    return body, rejected


def guard_json(payload, evidence) -> tuple[dict | None, list[str]]:
    """结构化输出（假设列表）同样过一遍数字守卫。"""
    if not isinstance(payload, dict):
        return None, []
    rejected_all: list[str] = []
    kept: dict = {}
    for key, value in payload.items():
        if isinstance(value, str):
            body, bad = guard(value, evidence)
            rejected_all.extend(bad)
            if body:
                kept[key] = body
        else:
            kept[key] = value
    if not kept:
        return None, rejected_all
    return kept, rejected_all


def summarize_rejections(rejected: list[str]) -> str:
    if not rejected:
        return ""
    unique = list(dict.fromkeys(rejected))[:5]
    return "已剔除模型文本中无法在证据里追溯的数字：" + "、".join(unique)


if __name__ == "__main__":
    sample = {"rows": [{"current_yield": 0.825, "delta_pp": -12.5, "current_inspected": 1400}]}
    print(guard("S2 工序良率 82.5%，环比下降 12.5 个百分点，样本 1400 件。"
                "另有 77.7% 的不良来自 E2，属于设备故障。", sample))
    print(guard("整体看起来还可以。", sample))
    print(json.dumps(_evidence_numbers(sample)))
