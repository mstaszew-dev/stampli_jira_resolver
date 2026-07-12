"""Claude Code CLI client — routes complex reasoning through `claude` (zsh function / Bedrock)."""

from __future__ import annotations

import json
import logging
import os
import shlex
import subprocess
import tempfile
from typing import Any

log = logging.getLogger(__name__)

_DEFAULT_TIMEOUT = 300
_HEALTH_TIMEOUT = 30


class ClaudeAgentClient:
    """Invoke Claude Code via the user's shell so `claude` function/alias from ~/.zshrc applies."""

    def __init__(self, config: dict[str, Any]):
        self._enabled = config.get("enabled", False)
        self._timeout = config.get("timeout_seconds", _DEFAULT_TIMEOUT)
        self._shell = config.get("shell", "/bin/zsh")
        # -i = interactive (load functions); -l = login shell (~/.zshrc)
        self._shell_flags = config.get("shell_flags", "-ilc")
        self._binary = config.get("binary", "")  # if set, skip shell and call binary directly
        self._env_extra = config.get("env", {})  # optional extra env vars for direct mode
        # zsh: ensure aliases expand in -c (functions from ~/.zshrc still load via -il)
        self._zsh_prelude = config.get("zsh_prelude", "setopt aliases 2>/dev/null; ")
        self._healthy: bool | None = None

    def _shell_invocation(self, inner_command: str) -> list[str]:
        """Build [shell, flags, full -c string] so `claude` resolves to ~/.zshrc function/alias."""
        if self._shell.endswith("zsh"):
            inner = f"{self._zsh_prelude}{inner_command}"
        else:
            inner = inner_command
        return [self._shell, self._shell_flags, inner]

    @property
    def enabled(self) -> bool:
        return self._enabled

    def health_check(self) -> bool:
        if not self._enabled:
            return False
        if self._healthy is not None:
            return self._healthy
        try:
            if self._binary:
                env = {**os.environ.copy(), **self._env_extra}
                r = subprocess.run(
                    [self._binary, "--version"],
                    capture_output=True,
                    text=True,
                    timeout=_HEALTH_TIMEOUT,
                    env=env,
                )
                ok = r.returncode == 0
            else:
                r = subprocess.run(
                    self._shell_invocation("claude --version"),
                    capture_output=True,
                    text=True,
                    timeout=_HEALTH_TIMEOUT,
                    env=os.environ.copy(),
                )
                ok = r.returncode == 0
            log.info("Claude CLI health check: %s", "OK" if ok else "UNAVAILABLE")
            self._healthy = ok
            return ok
        except (FileNotFoundError, subprocess.TimeoutExpired) as e:
            log.warning("Claude CLI health check failed: %s", e)
            self._healthy = False
            return False

    def get_info(self) -> dict[str, str]:
        info: dict[str, str] = {"backend": "claude-cli"}
        try:
            if self._binary:
                r = subprocess.run(
                    [self._binary, "--version"],
                    capture_output=True,
                    text=True,
                    timeout=_HEALTH_TIMEOUT,
                    env={**os.environ.copy(), **self._env_extra},
                )
            else:
                r = subprocess.run(
                    self._shell_invocation("claude --version"),
                    capture_output=True,
                    text=True,
                    timeout=_HEALTH_TIMEOUT,
                    env=os.environ.copy(),
                )
            if r.returncode == 0 and r.stdout.strip():
                info["version"] = r.stdout.strip().split("\n")[0][:200]
        except (FileNotFoundError, subprocess.TimeoutExpired):
            info["version"] = "unknown"
        return info

    def send_message(self, message: str, *, deliver_wa: bool = False) -> dict[str, Any]:
        if deliver_wa:
            log.debug("WhatsApp delivery was removed with OpenClaw; ignoring deliver_wa.")
        return self._claude_print(message)

    def notify_whatsapp(self, text: str) -> bool:
        log.info("WhatsApp notifications disabled (OpenClaw removed). Message: %s", text[:120])
        return False

    def analyze_ticket(
        self,
        ticket_key: str,
        summary: str,
        description: str,
        evidence_context: str,
    ) -> dict[str, Any]:
        prompt = (
            f"Analyze Stampli Jira ticket {ticket_key}.\n\n"
            f"Summary: {summary}\n\n"
            f"Description (truncated):\n{description[:2000]}\n\n"
            f"Evidence collected so far:\n{evidence_context}\n\n"
            "Instructions:\n"
            "1. Search the codebase (~/stampli/stampli1/core and payments) for relevant code.\n"
            "2. Check for similar resolved tickets in Cursor agent transcripts "
            "(/Users/mst/.cursor/projects/Users-mst-cursor/agent-transcripts/) when paths exist.\n"
            "3. Search GitHub org stampli for related PRs/issues mentioning this ticket key or area "
            "(conceptually: use gh search if available).\n"
            "4. If the environment is running, stampli triage/doctor may apply (stampli CLI per AGENTS.md).\n"
            "5. Provide structured root-cause analysis with:\n"
            "   - Most likely cause\n"
            "   - Relevant code files\n"
            "   - Recommended fix or next steps\n"
            "   - Confidence level (high/medium/low)\n\n"
            "Return your analysis as JSON with keys: cause, files, recommendation, confidence."
        )
        return self._claude_print(prompt)

    def plan_resolution(
        self,
        ticket_key: str,
        classification_summary: str,
        evidence_summary: str,
    ) -> dict[str, Any]:
        prompt = (
            f"Build a resolution plan for Stampli Jira ticket {ticket_key}.\n\n"
            f"Classification: {classification_summary}\n\n"
            f"Evidence:\n{evidence_summary}\n\n"
            "If the evidence includes **Related GitHub PRs**, use those URLs as primary code references "
            "for the affected subsystem (themes, files, and fixes described there apply to this ticket).\n\n"
            "Create a step-by-step resolution plan:\n"
            "1. What code changes are needed (if any)?\n"
            "2. What configuration changes are needed (if any)?\n"
            "3. What testing is required?\n"
            "4. What is the risk level?\n"
            "5. Can this be auto-resolved or does it need human review?\n\n"
            "Return your plan as JSON with keys: steps, code_changes, config_changes, "
            "testing, risk_level, auto_resolvable."
        )
        return self._claude_print(prompt)

    def _claude_print(self, prompt: str) -> dict[str, Any]:
        if not self._enabled:
            return {"error": "claude agent disabled", "fallback": True}
        if self._healthy is None:
            self.health_check()
        if self._healthy is False:
            return {"error": "claude CLI not available", "fallback": True}

        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".txt",
            delete=False,
            encoding="utf-8",
        ) as tf:
            tf.write(prompt)
            path = tf.name

        try:
            quoted = shlex.quote(path)
            if self._binary:
                env = {**os.environ.copy(), **self._env_extra}
                # claude -p "$(cat file)"
                inner = f'{shlex.quote(self._binary)} -p "$(cat {quoted})"'
                proc = subprocess.run(
                    self._shell_invocation(inner),
                    capture_output=True,
                    text=True,
                    timeout=self._timeout,
                    env=env,
                )
            else:
                inner = f'claude -p "$(cat {quoted})"'
                proc = subprocess.run(
                    self._shell_invocation(inner),
                    capture_output=True,
                    text=True,
                    timeout=self._timeout,
                    env=os.environ.copy(),
                )

            out = (proc.stdout or "").strip()
            err = (proc.stderr or "").strip()
            if proc.returncode != 0:
                log.warning("claude -p failed (rc=%s): %s", proc.returncode, err[:500])
                return {"error": err or f"exit code {proc.returncode}", "stderr": err, "stdout": out}

            if not out:
                return {"raw_output": "", "stderr": err}

            try:
                return json.loads(out)
            except json.JSONDecodeError:
                return {"raw_output": out, "stderr": err or None}

        except subprocess.TimeoutExpired:
            log.warning("claude -p timed out after %ss", self._timeout)
            return {"error": f"timeout after {self._timeout}s"}
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
