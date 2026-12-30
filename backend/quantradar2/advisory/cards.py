"""A single redacted layout shared by the local preview and the Feishu card."""
import re


def _markdown(value):
    # Feishu treats angle brackets, links, mentions and emphasis as markup.
    value = value.replace("<", "＜").replace(">", "＞").replace("@", "＠")
    value = re.sub(r"(?i)https?://", "网址已省略 ", value)
    return re.sub(r"([\\*_~\[\]|\x60])", r"\\\1", value)


def layout(body):
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    updated = bool(lines and lines[0] == "【数据补齐更新】")
    if updated:
        lines.pop(0)
    headline = lines.pop(0) if lines else "模拟仓 · 盘后跟踪"
    alert = headline.startswith("【数据预警】")
    name, _, meta = headline.removeprefix("【数据预警】").partition(" · 模拟仓 · ")
    if alert:
        title, color = "数据预警", "orange"
    elif "持仓快照" in meta:
        title, color = "持仓快照", "turquoise"
    elif lines and "月初条件预案" in lines[0]:
        title, color = "月初调仓预案", "purple"
    else:
        title, color = "持仓维持", "blue"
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
        elif line.startswith(("评分前五", "第 6 至 10 名")):
            key = "候选排名"
        elif re.match(r"\d{6}\.(SH|SZ|BJ)\b", line):
            key = "收盘持仓" if "持仓快照" in meta else "模拟仓明细"
        else:
            key = "盘后结论" if not groups else "执行条件"
        if not groups or groups[-1]["label"] != key:
            groups.append(dict(label=key, lines=[]))
        groups[-1]["lines"].append(line)
    return dict(template=color, title=f"{title} · {name}", subtitle=f"模拟仓 · {meta or '盘后跟踪'}", groups=groups)


def interactive(text):
    card = layout(text)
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
