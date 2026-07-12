# Removing OpenClaw (migrated to Claude CLI)

`stampli-jira-resolver` no longer calls `openclaw`. Tier‑2 reasoning uses **Claude Code** via your shell (`zsh -ilc` so the `claude` function in `~/.zshrc` applies, including Bedrock defaults).

## 1. Uninstall the OpenClaw npm package

```bash
npm uninstall -g openclaw
```

If the binary remains:

```bash
rm -f /opt/homebrew/bin/openclaw
```

## 2. Remove config and state (optional)

```bash
rm -rf ~/.openclaw
```

Back up anything you still need from `~/.openclaw/workspace/` before deleting.

## 3. Update resolver config

Rename the YAML block from `openclaw:` to `claude_agent:` or rely on **auto-migration** on load (see `config.py`).

Copy the new keys from `config/config.yaml.template`.

## 4. WhatsApp notifications

OpenClaw‑mediated WhatsApp delivery is **removed**. Progress is logged only; use Slack/email separately if needed.
