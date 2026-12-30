# 作者字段变更不再触发全量回归

编辑作者名也会触发全量回归。请修正风险判断，避免把表示作者的 `author`、`authors` 当成认证相关的 `auth`。

输入 `paths` 是一批变更文件的相对路径数组。目录名和文件名都要检查。作者单词可以独立出现，也可出现在驼峰名、下划线或连字符分隔的名字里，如 `BookAuthorId`、`AUTHOR_INFO`、`authors/label.py`。小写或首字母大写的作者单词后可接大写单词、分隔符或结尾。全大写的作者单词后只能接分隔符或结尾。保留 `AuthOrGuest` 和 `AUTHORIZATION` 的风险含义。

只要存在其他包含 `auth`、`permissions` 或 `schema` 的改动（忽略大小写），就输出 `{"level":"high-risk","scope":"full"}`，包括授权、认证和 OAuth。其余批次仍输出 `{"level":"small","scope":"delta"}`。

在项目目录运行 `python -X utf8 main.py`，从标准输入读一个 UTF-8 JSON 对象，只向标准输出写一个 JSON 值。Python 3.11 及以上，仅用标准库。
