"""Explain a delivery check with verifiable clauses from a room's own rulebook."""

import re
from pathlib import Path


def requests_check(prompt):
    return bool(
        re.search(
            r"交付检查|检查交付材料|(?:交付|提交|材料|交付物).{0,6}(?:还缺|缺哪些|缺什么|齐了吗|齐全吗)|还缺(?:什么|哪些)(?:交付物|材料|文件)",
            prompt,
        )
    )


def rulebook(files, selected):
    if selected:
        return next((f for f in files if f["id"] == selected), None), ""
    latest = {}
    for f in files:
        if f.get("origin") == "agent" or not re.search(
            r"章程|竞赛规程|参赛指南|交付要求|提交要求|参赛要求|竞赛要求|rulebook|guidelines",
            f["name"],
            re.I,
        ):
            continue
        path = Path(f["name"])
        stem = re.sub(r"[ _.-]+v(\d+)$", "", path.stem, flags=re.I)
        version = re.search(r"[ _.-]+v(\d+)$", path.stem, re.I)
        key = (stem.casefold(), path.suffix.lower())
        order = (int(version[1]) if version else 0, f.get("version", 1))
        if key not in latest or order >= latest[key][0]:
            latest[key] = (order, f)
    if len(latest) == 1:
        return next(iter(latest.values()))[1], ""
    if latest:
        return (
            None,
            "项目里有多份不同的参赛规则，请在输入框选择本次适用的章程后再检查。",
        )
    return (
        None,
        "项目里还没有可识别的章程。请上传当届参赛要求，或从输入框选择已有资料，再逐条核对。",
    )


def compare_clauses(attachment, files):
    """File-name matches establish presence only. Preserve the actual rule text."""
    lines = attachment["摘录"].splitlines()
    result = ["依据《" + attachment["文件名"] + "》 v" + str(attachment["版本"]) + "。"]
    available = {f["name"].casefold(): f for f in files if f["id"] != attachment["id"]}
    finals = {f["name"].casefold(): f for f in files if f.get("final")}
    in_list = False
    found = 0
    tasks = []
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line:
            in_list = False
            continue
        heading = re.fullmatch(
            r"[#\d一二三四五六七八九十、.\s]*(?:交付物|交付清单|提交材料|提交清单|所需材料|参赛材料|交付要求)[：:]?",
            line,
        )
        if heading:
            in_list = True
            continue
        listed = bool(in_list and re.match(r"[-*•\d（(一二三四五六七八九十]", line))
        if not listed:
            in_list = False
        if not (listed or re.search(r"提交|交付|上传|须附|需附", line)):
            continue
        if found >= 10:
            result.append("其余条款请继续核对原文。")
            break
        found += 1
        quote = line[:260]
        result.append(f"摘录第 {number} 行「{quote}」")
        if re.search(
            r"不必|无需|不需|免交|可选|选交|任选|或者|或|例如|示例|如有|若|如果|分组",
            line,
        ):
            result.append("这条包含条件、备选或示例，请确认本队适用范围。")
            continue
        # Only treat clearly delimited filenames as required names.
        names = re.findall(
            r"(?:[《「“`\"]|文件名[为：:]\s*|(?:提交|上传|附上)\s+|^\s*[-*]\s+)([\w ()（）.-]+\.(?:pdf|docx?|pptx?|xlsx?|csv|md|txt|zip|mp4|png|jpe?g))(?=[》」”`\"，。、,\s；;]|$)",
            line,
            re.I,
        )
        if not names:
            result.append("请按原文核对材料名称、内容和格式。")
        for name in dict.fromkeys(names):
            item = available.get(name.strip().casefold())
            if item:
                final = finals.get(name.strip().casefold())
                state = (
                    f"已选最终版为 v{final['version']}"
                    if final and final["id"] != item["id"]
                    else "已选为最终版"
                    if final
                    else "仅在队聊"
                    if item.get("artifact") is False
                    else "待选最终版"
                )
                result.append(
                    f"已找到同名文件《{item['name']}》 v{item['version']}（{state}），内容仍需复核。"
                )
            else:
                result.append(f"项目中尚未找到同名文件《{name}》。")
                tasks.append("核对并准备" + name)
    if not found:
        result.append(
            "在可读取的摘录中未定位到明确的提交条款，请提供交付清单或指定相应条款。"
        )
    if attachment.get("限长"):
        result.append("本次仅检查可读取的部分，请对照完整原文。")
    return "\n".join(result), list(dict.fromkeys(tasks))[:4]
