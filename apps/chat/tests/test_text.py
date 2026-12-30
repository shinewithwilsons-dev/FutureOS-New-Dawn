# SPDX-FileCopyrightText: © 2026 Toparma Ltd
import html as H
import re

import pytest

from future_chat import highlight, markdown, readers

C = {"soft": "#eee", "line": "#ccc", "link": "#00f", "muted": "#777"}


def prose(text):
    return "".join(p[1] for p in markdown.pieces(text, C) if p[0] == "html")


def test_blocks():
    t = "# Title\nSome **bold** and *slanted* and `x < y`.\n\n- one\n  - inner\n- [x] two\n\n1. a\n2. b\n\n> quoted\n\n---\n" \
        "| A | B |\n|---|--:|\n| 1 | a\\|b |\n| 2 |\n\n```python\nif x:\n    pass\n```\nend"
    p = markdown.pieces(t, C)
    assert [x[0] for x in p] == ["html", "code", "html"] and p[1][1:] == ("if x:\n    pass", "python", True)
    h = p[0][1]
    for want in ("Title</h2>", "<b>bold</b>", "<i>slanted</i>", "x &lt; y", "<ul><li>one<ul><li>inner</li></ul></li><li>☑ two</li></ul>",
                 "<ol start=\"1\"><li>a</li><li>b</li></ol>", "quoted", "<hr>", '<td align="right">a|b</td>', '<td align="right"></td>'):
        assert want in h, want


def test_nothing_in_an_answer_can_load_or_run():
    h = prose('<img src="file:///etc/passwd"> <script>x</script> ![p](https://x.io/a.png) [bad](javascript:alert(1)) [f](file:///etc) '
              '[q](https://x.io/"onclick="1)')
    assert "<img" not in h and "<script" not in h and "javascript:" not in h.replace("[bad](javascript:", "") and 'href="file' not in h
    assert re.findall(r'href="([^"]*)"', h) == ["https://x.io/a.png", "https://x.io/&quot;onclick=&quot;1"]


@pytest.mark.parametrize("text,want", [("2 * 3 * 4", "2 * 3 * 4"), ("snake_case_name", "snake_case_name"), ("cost $5 or $6", "cost $5 or $6"),
                                       ("a < b & c", "a &lt; b &amp; c"), (r"\*not\*", "*not*"), ("see https://a.io/b.", 'href="https://a.io/b"')])
def test_ordinary_text_is_left_alone(text, want):
    assert want in prose(text)


def test_maths():
    h = prose(r"So $x^2 + \frac{a}{b}$ and \(\alpha \le 3\).")
    assert "x<sup>2</sup>" in h and "(a)/(b)" in h and "α" in h and "≤" in h


def test_a_code_block_being_written_and_every_prefix():
    t = "Hi\n\n````md\n```\ninner\n```\n````\n\n| a | b |\n|--|--|\n| 1 | 2 |\n- x\n  1. y\n**z"
    assert markdown.pieces("```py\nx = 1", C) == [("code", "x = 1", "py", False)]
    assert markdown.pieces(t, C)[1][1] == "```\ninner\n```"
    for n in range(len(t)):
        markdown.pieces(t[:n], C)


def test_long_nasty_text_is_quick():
    import time
    t = time.time()
    for s in ("*" * 5000, "[" * 5000, "`" * 5000, "_a" * 3000, "$" * 3000, "| " * 3000, "<" * 5000, "**a " * 2000):
        markdown.pieces(s, C)
    assert time.time() - t < 5


def test_plain():
    assert markdown.plain("# T\n\n**b** `c` & <d>\n\n- x\n- y\n\n```sh\nls\n```") == "T\nb c & <d>\n• x\n• y\n\nls".replace("\n• x", "\n• x")


@pytest.mark.parametrize("lang", ["python", "sh", "js", "sql", "json", "html", "css", "diff", "yaml", "", "whatever"])
def test_colours_never_change_the_code(lang):
    code = 'def f(x): # note\n  return "a<b>\\"" + \'c\' // 2 /* z */ -- q\n<a href="x">&amp;</a> `t` """doc\n+1\n-2 $HOME'
    for dark in (False, True):
        out = highlight.html(code, lang, dark)
        assert H.unescape(re.sub(r"</?span[^>]*>", "", out)) == code
    if lang == "python":
        assert ">def</span>" in out and "# note</span>" in out


def test_readers(tmp_path):
    (tmp_path / "a.txt").write_bytes("caf\u00e9".encode("latin-1"))
    (tmp_path / "b.txt").write_text("caf\u00e9", encoding="utf-8")
    (tmp_path / "c.bin").write_bytes(b"\x00\x01")
    assert readers.text_of(tmp_path / "a.txt") == readers.text_of(tmp_path / "b.txt") == "caf\u00e9"
    for bad in ("c.bin", "none", "."):
        with pytest.raises(readers.CantRead):
            readers.text_of(tmp_path / bad)
