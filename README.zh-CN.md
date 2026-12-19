# rinova-skills

> English: [README.md](README.md)

一组 Agent Skill。每个 skill 是 `skills/` 下的一个独立目录，入口是 `SKILL.md`。

## Skill 列表

| Skill | 用途 |
| --- | --- |
| [collab](skills/collab/) | 用自然语言配置协作角色、权限、交接与模块工程规则。内置研发预设，支持中英文、自定义角色和混合技术栈。配置保存在 `.collab/settings.json`，日常按生成的 `AGENTS.md` 和细则执行。 |

## 用 AI 快速开始

在你要配置的项目根目录打开能读写文件、执行命令的 AI 编程助手。选择下面一段直接发送。生成协议需要 Python 3.8+，在线安装和升级还需要 Git 和 GitHub 访问权限。

### 首次使用：安装 Collab 并创建项目协作协议

默认项目不保留 Skill 副本。团队明确选择共享时只使用 `.agents/skills/collab/`。

```text
请为当前项目生成 Collab 协作协议。
从 https://github.com/rinova-studio/rinova-skills 获取最新的 collab/vX.Y.Z 正式标签，
仅在临时目录使用 skills/collab，读取 SKILL.md，不改个人安装。
如果已有 Collab，先检查版本和本地修改，不要直接覆盖。
请检查项目结构、现有规则和测试命令，推荐适合的预设，用简体中文沟通和生成文档。
一次列出需要我确认的关键选择，包括角色、测试、提交方式和已有 AGENTS.md 的处理方式。
确认后用 Collab 生成 AGENTS.md 和协议细则，运行 check，告诉我生成了哪些文件及检查结果。
不要提交或推送。
```

### 已安装：为新项目创建协议

预设可选 `solo`（单人开发）、`dev-test`（开发与测试分工）或 `team`（产品、设计、开发和测试）。下面以开发与测试分工为例。

```text
请用已安装的 Collab 为当前项目创建协作协议，采用 dev-test 预设，文档使用简体中文。
请从仓库识别测试命令，缺失时询问我。开发完成后自动交给测试，Git 由我手动提交。
如已有 AGENTS.md，先说明如何保留原有规则。确认配置后生成协议并运行 check。
```

生成后，AI 日常工作直接遵循 `AGENTS.md`。协议细则默认在 `docs/agents/`。如需让队友也能维护协议，可以在安装时配置 `vendor` 内置副本。

### 已有项目：升级 Collab 和项目协议

3.3.0 支持从两个发布批次的 3.2.0 及更早版本直接升级。若此前只更新了协议，可选完整迁移补齐遗漏的文档。保留 3.2 的历史说明、已有复核字段及原备份。没有待适配文档时跳过备份选择。

```text
请升级当前项目使用的 Collab 和项目协作协议。保留个人安装。
先确认实际使用的 Skill 路径、安装方式和项目协议版本。
从 https://github.com/rinova-studio/rinova-skills 查询最新的 collab/vX.Y.Z 正式标签。
先预览并列出版本变化、受影响的文件、新配置默认值及本地修改，等我确认后再应用同一标签。
先展示升级差异和待适配文档数量。用可点击选项让我选择范围，环境不支持时用编号。
1. 只升级现行协议，保留项目历史文档原样。
2. 完整迁移。
3. 取消。
仅当我选完整迁移且有文档需要适配时，再单独让我选择文档备份策略。
1. 保留备份（默认推荐）。
2. 验证成功后不保留本次新建的文档备份。
不要清理已有备份或其他类型的备份。按选择重新预览，确认后用相同来源、范围和策略应用。
仅升级协议用 --documents protocol，完整迁移用 --documents full 并按选择加 --document-backups keep 或 discard。
若候选脚本不支持这些选项，请说明限制并停止，不要自行删除备份。
保留现有配置和项目补充；遇到手改冲突、缺少副本清单或需要重新翻译时，先说明再处理。
完成后运行 check，分别报告 Skill 和项目协议的版本及未解决的问题。不要提交或推送。
```

只想了解当前状态时，发送「检查当前项目的 Collab 协议，不修改文件」可离线体检。发送「查询 Collab 最新正式版本，不安装」只查询远程标签。

## 手动安装与升级

从已下载的正式版本仓库根目录运行。以下示例将 Collab 首次安装到全局目录，项目级安装可将目标换成项目内的 `.agents/skills/`。请按工具实际读取的路径调整。

```bash
mkdir -p "$HOME/.agents/skills"
cp -R skills/collab "$HOME/.agents/skills/"
```

升级时，在已配置协议的项目根目录运行。先预览版本和文件变化。

```bash
SKILL="$HOME/.agents/skills/collab"
python3 "$SKILL/scripts/update.py" --project . --project-only
```

`update.py` 和 `collab.py generate` 共用以下选项。只升级协议用 `--documents protocol`，不传备份参数。完整迁移用 `--documents full`，另选 `--document-backups keep` 或 `--document-backups discard`。命令行不弹窗，省略参数时默认完整迁移并保留备份。取消时不执行写入。预览和执行使用相同的选项，仅切换 `--apply` 或 `--dry-run`。先检查两份脚本的 `--help`，旧安装器不支持时从已核实且支持选项的候选目录运行。

将下方的 `collab/vX.Y.Z` 换成刚才确认的完整标签，再执行升级。

```bash
TAG="collab/vX.Y.Z"
python3 "$SKILL/scripts/update.py" --project . --project-only --tag "$TAG" --apply
```

旧版本没有更新器时，从可信新版的 Skill 目录运行，指定 `--source . --target "$SKILL"` 和项目绝对路径。软链接、内置副本、离线升级和翻译项目见[升级指南](skills/collab/references/upgrade.zh-CN.md)。

## 维护和发布

每个 Skill 单独维护版本，目录名与入口的 `name` 一致。版本写入该目录的 `VERSION` 文件，已有 Python 版本常量的 Skill 可沿用 `scripts/<name>.py` 中的 `VERSION`。每个 Skill 都应能单独复制安装。

```bash
python3 scripts/verify.py
python3 scripts/verify.py --skill collab
python3 scripts/release.py collab
```

第一条检查整个仓库及多 Skill 隔离，第二条只验证指定 Skill。第三条预览该 Skill 的发布标签。确认改动已提交后，加 `--create-tag` 在本地创建附注标签。脚本不会推送。发布前核对远程同名标签，发布时只推送所选标签。

## 许可证

[MIT](LICENSE)
