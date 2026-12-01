# Eval Harness

## 目标

定义 SmartAccess 关键场景的回归评测方式，确保文档、契约和运行时设计能互相映射。

## 评测范围

- 锚点集创建
- 工作流生成
- UI 执行
- OCR 命中与超时
- 无观测默认等待
- 停止/取消中断轮询
- 异常恢复
- 平台模板与 trace 同步
- 串口调试助手 UDP 服务打开/发送
- Windows 计算器运算与 OCR 结果证明
- 飞书（Linux/X11）搜索与 OCR 结果证明

## 评测维度

- 场景覆盖度
- 契约完整性
- 关键状态流转正确性
- 失败处理是否可追溯
- 旧字段是否已从主路径删除

## 验收门槛

- 八个关键场景全部有 eval case（测试按 cases 目录实际数量校验，不再写死）。
- 每个 eval case 都能指向相关 memory、skill、agent、contract。
- 契约测试覆盖 `anchors.yaml`、简化 `workflow.yaml` 和步骤级 `run_trace.jsonl`。
- 运行测试覆盖 OCR 命中成功、OCR 超时失败、无观测默认等待、缺失锚点失败、停止中断轮询。
- 任何新增仪器接入都必须补充或复用 eval case。


## 可执行化（M0-5）

`cases/*.yaml` 不再只是场景说明，而是可运行的检查：

```bash
python -m pytest tests/eval -q
```

- 设计类场景（01-05）：检查契约与结构是否仍然成立。
- 能力类场景（06-08）：通过 `inputs.ocr_script` 提供脚本化 OCR，**离线真跑一遍编排器**，
  再检查 trace 事实（期望文本、观测区、匹配结果）。

新增 `pass_criteria` 必须同时在 `src/smartaccess/eval/criteria.py` 注册，
否则该 case 会以「未注册的通过标准」失败。

## 通用判据（M-UI 后续）

`final_step_expected_text_observed` 从 `inputs.expected_final_text` 读取末步 OCR 的期望文本，
并要求 trace 中真实观测到；新 case 不必再复制 `*_is_46` 这类按场景写死的判据。
