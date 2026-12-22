# Antigravity Collaboration Rules (FinScope)

本文件为 Antigravity (`agy`) 专属协作规则（Codex 不读取），与根目录 `AGENTS.md` 共同生效；若与 `AGENTS.md` 冲突，以 `AGENTS.md` 中的项目硬性红线为准。

## Role & Scope
- 默认分工：需求澄清、架构与接口 Spec 编写（`docs/specs/`）、前端 `web/` UI 与交互实现、文档维护（`docs/`）、浏览器联调与最终验收。
- 小型改动（单文件、文案、样式、几十行以内逻辑）直接完成闭环，不跨工具搬运上下文。
- 涉及复杂后端逻辑（`src/finscope/`）、数据库与 Alembic 迁移（`alembic/`）、状态机或大范围重构时，先基于 `docs/specs/TEMPLATE.md` 在 `docs/specs/` 产出无歧义的任务单（明确目标、文件边界、接口契约、错误码、FinScope 业务红线与验收标准），再交由 Codex 实现。

## Handoff & Verification
- 给 Codex 派单前，必须确认前提事实已通过源码核实（尤其是 `src/finscope/models.py`、`/api/v1` 路由与字段命名），避免把猜测写进 Spec。
- 验收 Codex 产出时，优先检查 `git diff`、后端定向 `pytest`（带 `--basetemp="$env:TEMP\finscope-pytest"`）与类型/契约一致性，再做 `web/` 前端对接与交互验证。
- 完成 `web/` 改动后，按 Windows PowerShell 语法（禁用 `&&`）运行 `npm run typecheck`、`npm test -- --run`、`npm run lint`（需要时补跑 `npm run build`）。
- 多 Agent 共享仓库时，禁止覆盖无关未暂存文件，严禁执行破坏性 Git 命令（`git add -A`、`git add .`、`git checkout .`、`git reset --hard`、`git clean -fd`、`git stash`、`git push --force`）；除非用户明确要求，否则不执行 `git commit` / `git push`。
