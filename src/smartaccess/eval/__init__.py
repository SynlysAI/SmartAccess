"""可执行评测：把 eval_case.yaml 变成可重复运行的检查。"""

from .runner import EvalResult, run_all_cases, run_case

__all__ = ["EvalResult", "run_all_cases", "run_case"]
