# rinova-skills

> 中文：[README.zh-CN.md](README.zh-CN.md)

A collection of Agent Skills. Each skill lives in its own directory under `skills/`, with `SKILL.md` as its entry point.

## Skills

| Skill | What it does |
| --- | --- |
| [collab](skills/collab/) | Configure roles, permissions, handoffs and module conventions in natural language. Includes engineering presets, custom roles, mixed stacks and English and Chinese templates. Settings live in `.collab/settings.json`. Daily work follows the generated `AGENTS.md` and guides. |

## Quick start with an AI coding assistant

Open the project you want to configure in an AI coding assistant that can edit files and run commands. Copy the prompt that matches your starting point. Generation requires Python 3.8+. Online installation and upgrades also require Git and access to GitHub.

### First use: install Collab and create the project protocol

Projects keep no skill copy by default. Teams opting into a shared copy use only `.agents/skills/collab/`.

```text
Set up the Collab protocol for this project.
Get the latest stable collab/vX.Y.Z tag from https://github.com/rinova-studio/rinova-skills.
Use only skills/collab from a temporary directory and read SKILL.md. Preserve personal installations.
If Collab already exists, check its version and local edits before replacing anything.
Inspect the project structure, existing rules and test commands. Recommend a preset and use English for chat and docs.
Ask me to confirm key choices together, including roles, testing, commit mode and how to handle any existing AGENTS.md.
Once confirmed, use Collab to generate AGENTS.md and the protocol docs, run check and report the files and results.
Do not commit or push.
```

### Already installed: set up a new project

Choose `solo` for a single developer, `dev-test` for separate development and testing roles, or `team` for product, design, development and testing. This example uses separate development and testing roles.

```text
Use the installed Collab skill to set up this project with the dev-test preset and English documentation.
Identify test commands from the repository and ask me about missing ones.
Hand off automatically from development to testing. Leave Git commits to me.
If AGENTS.md exists, explain how to preserve its rules. Confirm the config, then generate the protocol and run check.
```

After setup, the AI follows `AGENTS.md` directly. Detailed rules live in `docs/agents/` by default. Configure a `vendor` copy during setup if teammates also need to maintain the protocol.

### Existing project: upgrade Collab and the project protocol

Upgrade directly to 3.3.0 from either build of 3.2.0 or earlier versions. If you updated only the protocol, choose full migration to include previously skipped documents. Preserve 3.2 annotations, existing review fields and prior backups. Skip the backup choice when no documents qualify.

```text
Upgrade the Collab skill used by this project and its collaboration protocol. Preserve personal installations.
Identify the active skill path, installation method and installed protocol version.
Find the latest stable collab/vX.Y.Z tag at https://github.com/rinova-studio/rinova-skills.
Preview version changes, affected files, new defaults and local edits. Wait for my approval before applying that exact tag.
Show the upgrade diff and affected document count. Offer clickable choices, or numbered choices if unavailable.
1. Upgrade the protocol only and leave project history untouched.
2. Full migration.
3. Cancel.
Only if I select full migration and documents need adapting, ask separately about document backups.
1. Keep backups (recommended default).
2. Remove only document backups created by this run after verification succeeds.
Preserve earlier and unrelated backups. Preview my choices again and apply the same source, scope and policy after confirmation.
Use --documents protocol for protocol only, or --documents full with --document-backups keep or discard as selected.
If the candidate scripts lack these options, explain the limitation and stop. Do not manually delete backups.
Preserve existing settings and project notes. Flag manual edits, missing inventories or required retranslation before proceeding.
Run check afterward. Report the skill and protocol versions separately, along with any unresolved issues. Do not commit or push.
```

For an offline audit, ask “Check this project's Collab protocol without changing files.” To query remote tags only, ask “Check the latest stable Collab version without installing it.”

## Manual installation and upgrades

Run the following from the root of a downloaded stable release for a first-time global installation. For project scope, use the project's `.agents/skills/` directory. Adjust the path to match your tool.

```bash
mkdir -p "$HOME/.agents/skills"
cp -R skills/collab "$HOME/.agents/skills/"
```

To upgrade, start in the root of a project with an existing protocol. Preview the version and file changes first.

```bash
SKILL="$HOME/.agents/skills/collab"
python3 "$SKILL/scripts/update.py" --project . --project-only
```

`update.py` and `collab.py generate` share these options. Use `--documents protocol` without a backup option for protocol only. Use `--documents full` with `--document-backups keep` or `--document-backups discard` for full migration. The CLI is noninteractive and defaults to full migration with backups retained. Cancel by skipping the write. Use identical options for preview and application, toggling only `--apply` or `--dry-run`. Check both scripts with `--help`. If the installed updater lacks these options, run from a verified candidate directory supporting them.

Replace `collab/vX.Y.Z` below with the exact tag you approved, then run the upgrade.

```bash
TAG="collab/vX.Y.Z"
python3 "$SKILL/scripts/update.py" --project . --project-only --tag "$TAG" --apply
```

If the old copy lacks an updater, run from a trusted new skill directory with `--source . --target "$SKILL"` and an absolute project path. See the [upgrade guide](skills/collab/references/upgrade.md) for symlinks, vendored copies, offline upgrades and translated projects.

## Maintenance and releases

Each skill owns its version and must work when copied alone. Match the directory to the entry's `name`. Store the version in a `VERSION` file in the skill directory or keep the existing `VERSION` constant in `scripts/<name>.py`.

```bash
python3 scripts/verify.py
python3 scripts/verify.py --skill collab
python3 scripts/release.py collab
```

The first command checks the repository and skill isolation. The second checks one skill. The third previews its release tag. After committing the changes, add `--create-tag` to create a local annotated tag. The script never pushes. Check for a matching remote tag before release and push only the selected tag.

## License

[MIT](LICENSE)
