"""名詞百科完整性：程式裡引用到的每個名詞 id 都要存在（否則小白點「?」會沒反應）。"""
import re
from pathlib import Path

from alphascope import glossary
from alphascope.backtest import strategies

SRC = Path(__file__).resolve().parent.parent / "alphascope"
PATTERNS = [
    r"term_link\(\s*['\"]([a-z0-9_]+)['\"]",
    r"HelpButton\(\s*['\"]([a-z0-9_]+)['\"]",
    r"TermButton\(\s*['\"]([a-z0-9_]+)['\"]",
    r"\bterm\s*=\s*['\"]([a-z0-9_]+)['\"]",
    r"Warning_\([^)]*?,\s*['\"]([a-z0-9_]+)['\"]\)",
]


def referenced_ids() -> dict[str, str]:
    found = {}
    for p in SRC.rglob("*.py"):
        text = p.read_text(encoding="utf-8")
        for pat in PATTERNS:
            for m in re.finditer(pat, text):
                found.setdefault(m.group(1), p.name)
        # StatTile / Card 的第二個參數：("cagr", "年化報酬", "cagr") 這種三元組
        # （中間那格是中文標題，用來排除 ("left", "bottom", "right") 這類非名詞的三元組）
        for m in re.finditer(r"\(\"[a-z_0-9]+\",\s*\"[^\"]*[\u4e00-\u9fff][^\"]*\",\s*\"([a-z0-9_]+)\"\)", text):
            found.setdefault(m.group(1), p.name)
    return found


def test_all_referenced_terms_exist():
    missing = {k: v for k, v in referenced_ids().items() if glossary.get(k) is None}
    assert not missing, f"名詞百科缺少：{missing}"


def test_strategy_terms_exist():
    for st in strategies.STRATEGIES:
        for t in st.terms + [p.term for p in st.params if p.term]:
            assert glossary.get(t), f"{st.id} 引用了不存在的名詞 {t}"


def test_related_links_and_categories_valid():
    ids = {t.id for t in glossary.TERMS}
    assert len(ids) == len(glossary.TERMS), "名詞 id 重複"
    for t in glossary.TERMS:
        assert t.cat in glossary.CATS, f"{t.id} 的分類 {t.cat} 不存在"
        assert t.short and t.analogy and t.detail, f"{t.id} 缺少解釋"
        for r in t.related:
            assert r in ids, f"{t.id} 的相關名詞 {r} 不存在"


def test_search_finds_chinese_and_english():
    assert any(t.id == "rsi" for t in glossary.search("RSI"))
    assert any(t.id == "per" for t in glossary.search("本益比"))
