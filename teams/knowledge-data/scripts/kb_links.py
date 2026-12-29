"""组装上下文时按 Markdown 源文件的位置换算链接，不访问链接目标或工作区。"""

import posixpath
import re


# 只替换链接和图片的目标，保留标签、标题和引用名称。先跳过示例和注释。
_TOKEN = re.compile(r"""
    ^(?:[ ]{4}|\t)[^\n]*
  | <!-- .*? (?: --> | \Z )
  | (?<!`) (?P<ticks>`+) (?!`) .*? (?<!`) (?P=ticks) (?!`)
  | (?P<label> (?<!\\) \[ [^\[\]\n]* \]\( [ \t]* | ^[ ]{0,3} \[ [^\[\]\n]+ \]: [ \t]* )
    (?P<url> <[^<>\n]+> | (?: \\[^\n] | [^\s()\\] | \( (?: \\[^\n] | [^\s()\\] )* \) )+ )
""", re.VERBOSE | re.MULTILINE | re.DOTALL)
_ABSOLUTE = re.compile(r"^(?:[a-zA-Z][a-zA-Z0-9+.-]*:|[/\\#?])")
_FENCE = re.compile(r"^ {0,3}(```+|~~~+)")


def rebase(text, prefix):
    """prefix 是从输出目录回到原文目录的相对路径，统一使用 Git 的正斜杠。"""
    if "](" not in text and "]:" not in text:
        return text

    def replace(match):
        url = match["url"]
        if not url:
            return match[0]
        target = url[1:-1] if url.startswith("<") else url
        if _ABSOLUTE.match(target):
            return match[0]
        path = re.split(r"[?#]", target, maxsplit=1)[0]
        relative = posixpath.normpath(posixpath.join(prefix, path))
        if path.endswith("/"):
            relative += "/"
        return match["label"] + url.replace(path, relative, 1)

    # 围栏可多于三个字符，短围栏不能提前结束示例。
    chunks, prose, fence = [], [], None
    for line in text.splitlines(keepends=True):
        if fence:
            chunks.append(line)
            if fence.fullmatch(line):
                fence = None
        elif opening := _FENCE.match(line):
            chunks.extend((_TOKEN.sub(replace, "".join(prose)), line))
            prose.clear()
            mark = opening[1]
            fence = re.compile(r" {0,3}" + mark + mark[0] + r"*\s*")
        else:
            prose.append(line)
    chunks.append(_TOKEN.sub(replace, "".join(prose)))
    return "".join(chunks)
