# legal-plays Specification

## Purpose

让出牌助手和复盘助手共享完整合法选择，在含红心级牌、双副重复牌和指定牌型的情况下仍能可靠识别可压制或一次出清的机会。

## Requirements

### Requirement: 合法候选

系统 SHALL 允许完整的红心级牌分配，不能将合法压制误判为只能过牌。

#### Scenario: 红心级牌补末对

- **WHEN** 打 2，持 2H、3S、3C、4H、4C、5H 跟三连对 223344
- **THEN** 可以出 334455

### Requirement: 模型决策

模型 MUST 仅能选择实际展示的整数编号。

#### Scenario: 越界返回

- **WHEN** 模型选择未列出的编号
- **THEN** 严格模式停止，普通模式返回规则决策及其对应说明
