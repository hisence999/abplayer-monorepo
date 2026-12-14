# -*- coding: utf-8 -*-
"""类型名的规范写法。检索展开不在这里接，只保留入库收敛用的同义词表。"""
from __future__ import annotations

from typing import Dict, List

CONCEPTS: Dict[str, List[str]] = {
    "丝袜": ["丝袜", "絲襪", "裤袜", "連褲襪", "连裤袜", "パンスト", "ストッキング",
             "stocking", "pantyhose", "tights"],
    "巨乳": ["巨乳", "爆乳", "big tits", "bigtits", "large breasts"],
    "熟女": ["熟女", "年上", "高齢", "高龄", "MILF", "おばさん"],
    "人妻": ["人妻", "已婚", "主妇", "主婦", "married", "wife"],
    "学生": ["学生", "學生", "女子校生", "スクール", "schoolgirl", "校服"],
    "教师": ["教师", "教師", "女教师", "女教師", "先生", "teacher"],
    "护士": ["护士", "護士", "ナース", "看護師", "nurse"],
    "女仆": ["女仆", "女僕", "メイド", "maid"],
    "泳装": ["泳装", "泳裝", "水着", "泳衣", "比基尼", "ビキニ", "swimsuit", "bikini"],
    "和服": ["和服", "着物", "浴衣", "kimono"],
    "办公室": ["办公室", "辦公室", "OL", "职场", "キャリアウーマン", "office lady"],
    "姐妹": ["姐妹", "姊妹", "姉妹", "sisters"],
    "母亲": ["母亲", "母親", "義母", "义母", "ママ"],
    "露出": ["露出", "野外", "户外", "青姦", "outdoor"],
    "束缚": ["束缚", "束縛", "緊縛", "捆绑", "縛り", "bondage"],
    "蕾丝": ["蕾丝", "蕾絲", "レース", "lace"],
    "眼镜": ["眼镜", "眼鏡", "メガネ", "glasses"],
}

_ALIAS: Dict[str, str] = {}
for _canon, _words in CONCEPTS.items():
    for _w in _words:
        _ALIAS.setdefault(_w.strip().lower(), _canon)


def canonical_term(term: str) -> str:
    """絲襪 / パンスト / stockings 收敛成「丝袜」。没收录的原样返回。"""
    t = str(term or "").strip()
    if not t:
        return ""
    key = t.lower()
    hit = _ALIAS.get(key)
    if hit:
        return hit
    if len(key) > 3 and key.endswith("s"):
        hit = _ALIAS.get(key[:-1])
        if hit:
            return hit
    return t
