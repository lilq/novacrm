"""CC11 词级 diff 包（纯函数，无 IO）。"""
from ai.diff.word_diff import DiffError, apply_hunks, diff_texts, tokenize

__all__ = ["DiffError", "apply_hunks", "diff_texts", "tokenize"]
