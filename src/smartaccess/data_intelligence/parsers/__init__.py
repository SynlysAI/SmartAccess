"""parser 引擎注册：``kind`` → 配置模型、解析函数、输出模型。

parser 是**声明式**的：``parser.yaml`` 只描述参数（列名、分隔符、单位、峰阈值、QC 规则），
真正读文件的是这里固定的几个引擎。这样 parser 版本可以像其他软件产物一样被哈希、
离线评测和回滚（M3 Parser RSI），而不用在站上执行任意代码。
"""

from __future__ import annotations

from .base import Engine, ParseError
from .spectrum_csv import KIND as SPECTRUM_KIND, engine as SPECTRUM_ENGINE

ENGINES: dict[str, Engine] = {SPECTRUM_KIND: SPECTRUM_ENGINE}


def engine_for(kind: str) -> Engine:
    """返回引擎；未知 kind 抛 ``KeyError``。"""

    try:
        return ENGINES[kind]
    except KeyError as exc:
        raise KeyError(
            f"unknown parser kind {kind!r}; available: {', '.join(sorted(ENGINES))}"
        ) from exc


__all__ = ["ENGINES", "Engine", "ParseError", "engine_for"]
