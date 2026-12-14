## Why

2026-12-14，用户要求同步项目说明、纳入开发流程并提交远程。Git 基线 `c2a5885`，本地已完成牌面、开发规范、统一引擎和人机对局。原流程没有单独核对说明的环节，容易遗漏启动命令、依赖和兼容性变化。

## What Changes

- 在首页说明离线启动、回放和模型切换，建立按日期记录用户可见变化的更新日志。
- 在 OpenSpec 的任务、实施与审核中记录文档影响、相关路径和复验结果，检查缺失说明和未填写的模板。
- 复验后把本轮成果和说明一起提交到 origin/master。不创建发行标签，不改写远程历史。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `development-workflow` 增加说明文件同步和验收要求。

## Impact

影响 README、更新日志、OpenSpec 规范和检查器。保留旧变更的审核事实。本次流程调整不改变牌局语义。
