"""A single redacted layout shared by the local preview and the Feishu card."""
import re


def _markdown(value):
    # Feishu treats angle brackets, links, mentions and emphasis as markup.
    value = value.replace("<", "＜").replace(">", "＞").replace("@", "＠")
    value = re.sub(r"(?i)https?://", "网址已省略 ", value)
    return re.sub(r"([\\*_~\[\]|\x60])", r"\\\1", value)


KINDS = {
    "warning": ("数据预警", "orange"),
    "plan": ("月初调仓预案", "purple"),
    "hold": ("持仓维持", "blue"),
    "snapshot": ("持仓快照", "turquoise"),
}


def label(value):
    return " ".join(value.split())[:64]


def layout(body, signal=None):
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    updated = bool(lines and lines[0] == "【数据补齐更新】")
    if updated:
        lines.pop(0)
    headline = lines.pop(0) if lines else ""
    if signal:
        kind = signal["kind"]
        strategy = label(signal["strategy_name"])
        name = label(signal.get("portfolio_name") or strategy)
        if name == strategy + " · 投资建议跟踪":
            name = strategy
        parts = [signal["trade_date"] + " 盘后"]
        if strategy != name:
            parts.append(strategy)
        if signal.get("revision_number"):
            parts.append("v" + str(signal["revision_number"]))
        if kind == "snapshot":
            model = signal.get("snapshot", {}).get("execution_model")
            parts.append("日线开盘近似" if model == "daily_open_approximation" else "原生日频")
        meta = " · ".join(parts)
    else:
        kind = "warning" if headline.startswith("【数据预警】") else "notice"
        name, _, meta = headline.removeprefix("【数据预警】").partition(" · 模拟仓 · ")
    alert = kind == "warning"
    title, color = KINDS.get(kind, ("盘后跟踪", "blue"))
    if updated:
        title = "数据补齐更新 · " + title
    groups = []
    for line in lines:
        if re.match(r"^沪深 300\s+[\d,]+\.", line) or line.startswith("220 日位置"):
            key = "指数与温度"
        elif line.startswith(("仅作策略模拟", "仅记录模拟仓", "本次暂停")):
            key = "说明"
        elif alert:
            key = "待核验数据"
        elif line == "排名变化原因" and kind in {"plan", "hold", "notice"}:
            groups.append(dict(label=line, lines=[]))
            continue
        elif (groups and groups[-1]["label"] == "排名变化原因"
              and (not groups[-1]["lines"] or line.startswith("• "))):
            key = "排名变化原因"
        elif line.startswith(("评分前五", "第 6 至 10 名")):
            key = "候选排名"
        elif re.match(r"\d{6}\.(SH|SZ|BJ)\b", line):
            key = "收盘持仓" if kind == "snapshot" else "模拟仓明细"
        else:
            key = "盘后结论" if not groups else "执行条件"
        if not groups or groups[-1]["label"] != key:
            groups.append(dict(label=key, lines=[]))
        groups[-1]["lines"].append(line)
    return dict(template=color, title=f"{title} · {name}", subtitle=f"模拟仓 · {meta or '盘后跟踪'}", groups=groups)


def interactive(text):
    card = text if isinstance(text, dict) else layout(text)
    blocks = []
    for group in card["groups"]:
        if blocks:
            blocks.append({"tag": "hr"})
        content = "\n".join(_markdown(line) for line in group["lines"])
        blocks.append(dict(tag="markdown", content=f"**{group['label']}**\n{content}"))
    if not blocks:
        blocks.append(dict(tag="markdown", content="仅作模拟跟踪，未接入券商。"))
    return {"schema": "2.0", "config": {"wide_screen_mode": True, "update_multi": True},
            "header": {"template": card["template"], "title": {"tag": "plain_text", "content": card["title"]},
                       "subtitle": {"tag": "plain_text", "content": card["subtitle"]}},
            "body": {"elements": blocks}}
