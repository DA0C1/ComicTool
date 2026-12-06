# -*- coding: utf-8 -*-
"""URL 提取准确性测试（边界/校验/去重）。"""
import sys

sys.path.insert(0, r"E:\ComicTool")
import comic_downloader_gui as g

CASES = [
    # (说明, 输入, 期望)
    ("中文逗号结尾", "看这个 https://example.com/a/123，还有", ["https://example.com/a/123"]),
    ("中文句号结尾", "https://example.com/a。", ["https://example.com/a"]),
    ("成对括号保留", "https://en.wikipedia.org/wiki/Foo_(bar)", ["https://en.wikipedia.org/wiki/Foo_(bar)"]),
    ("外层括号去掉", "(https://example.com/a)", ["https://example.com/a"]),
    ("尖括号/引号", "<https://example.com/a> 和 \"https://example.com/b\"",
     ["https://example.com/a", "https://example.com/b"]),
    ("Markdown 链接", "[点我](https://example.com/a?x=1)", ["https://example.com/a?x=1"]),
    ("HTML 实体", "https://example.com/a?x=1&amp;y=2", ["https://example.com/a?x=1&y=2"]),
    ("大小写+末尾斜杠去重", "HTTP://EXAMPLE.COM/A/ 和 http://example.com/A",
     ["HTTP://EXAMPLE.COM/A/"]),
    ("默认端口去重", "https://example.com:443/a 和 https://example.com/a",
     ["https://example.com:443/a"]),
    ("非默认端口保留", "https://example.com:8443/a", ["https://example.com:8443/a"]),
    ("localhost", "http://localhost:8080/x", ["http://localhost:8080/x"]),
    ("IPv4", "http://192.168.1.10/a", ["http://192.168.1.10/a"]),
    ("无点主机拒绝", "http://foo/bar", []),
    ("空主机拒绝", "http:// 后面没东西", []),
    ("中文路径保留", "https://example.com/路径?q=中文。", ["https://example.com/路径?q=中文"]),
    ("多链接混合", "a https://a.com/1，b https://b.com/2。c https://a.com/1",
     ["https://a.com/1", "https://b.com/2"]),
    ("查询串保留", "https://a.com/s?p=1&q=2#frag", ["https://a.com/s?p=1&q=2#frag"]),
    # 前后夹文字/数字
    ("前缀文字数字", "abc123https://example.com/a", ["https://example.com/a"]),
    ("前缀年份中文", "2024年https://example.com/a", ["https://example.com/a"]),
    ("空格后数字", "https://example.com/a 123", ["https://example.com/a"]),
    ("中文逗号后数字", "https://example.com/a，123", ["https://example.com/a"]),
    ("紧贴中文裁掉", "https://example.com/a这是说明", ["https://example.com/a"]),
    ("锚点后中文裁掉", "https://example.com/a#frag后文", ["https://example.com/a#frag"]),
    ("查询后中文裁掉", "https://example.com/a?x=1&更多", ["https://example.com/a?x=1"]),
    ("真中文路径保留", "https://example.com/路径", ["https://example.com/路径"]),
    ("中文查询值保留", "https://example.com/路径?q=中文", ["https://example.com/路径?q=中文"]),
    ("尾部残符", "https://example.com/a& https://example.com/b% https://example.com/c=",
     ["https://example.com/a", "https://example.com/b", "https://example.com/c"]),
    ("数字结尾保留", "https://example.com/a123", ["https://example.com/a123"]),
]

# 输入解析：URL | 章节名
_item_cases = [
    ("普通多行", "https://a.com/1\nhttps://a.com/2",
     ["https://a.com/1", "https://a.com/2"], {}),
    ("链接在左", "https://a.com/2 | 海贼王 第2话",
     ["https://a.com/2"], {"https://a.com/2": "海贼王 第2话"}),
    ("链接在右", "海贼王 第3话 | https://a.com/3",
     ["https://a.com/3"], {"https://a.com/3": "海贼王 第3话"}),
]
for name, text, eu, eo in _item_cases:
    gu, go = g.parse_url_items(text)
    ok = gu == eu and go == eo
    print("%s %-10s urls=%r overrides=%r" % ("PASS" if ok else "FAIL", name, gu, go))
    if not ok:
        CASES.append((name, text, eu))

fails = 0
for name, text, expect in CASES:
    got = g.extract_urls(text)
    ok = got == expect
    print("%s %-14s got=%r" % ("PASS" if ok else "FAIL", name, got))
    if not ok:
        print("      expect=%r" % (expect,))
        fails += 1
print("SUMMARY passed=%d failed=%d" % (len(CASES) - fails, fails))
sys.exit(1 if fails else 0)
