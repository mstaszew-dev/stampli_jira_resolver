"""Bridge to the stampli CLI for runtime diagnostics and code search."""

from __future__ import annotations

import json
import logging
import subprocess
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

_CMD_TIMEOUT = 30


class StampliIntegration:
    """Execute stampli CLI commands and codebase searches for evidence collection."""

    def __init__(self, config: dict[str, Any], claude_agent: Any | None = None):
        self._core_dirs = [Path(d).expanduser() for d in config.get("core_dirs", [])]
        self._runstate = config.get("default_runstate", "ENV1")
        self._search_paths = [Path(d).expanduser() for d in config.get("search_paths", [])]
        self._claude_agent = claude_agent

    def _run(self, args: list[str], timeout: int = _CMD_TIMEOUT) -> tuple[int, str, str]:
        cmd_str = " ".join(args)
        log.info("Running: %s", cmd_str)
        try:
            result = subprocess.run(
                args,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            return result.returncode, result.stdout, result.stderr
        except FileNotFoundError:
            log.warning("Command not found: %s", args[0])
            return 127, "", f"Command not found: {args[0]}"
        except subprocess.TimeoutExpired:
            log.warning("Command timed out after %ds: %s", timeout, cmd_str)
            return 124, "", f"Timeout after {timeout}s"

    def _run_json(self, args: list[str]) -> dict[str, Any]:
        code, stdout, stderr = self._run(args)
        if code != 0:
            return {"error": stderr or f"exit code {code}", "exit_code": code}
        try:
            return json.loads(stdout)
        except json.JSONDecodeError:
            return {"raw_output": stdout, "exit_code": code}

    def triage(self, runstate: str | None = None) -> dict[str, Any]:
        rs = runstate or self._runstate
        return self._run_json(["stampli", "--json", "triage", rs, "auto"])

    def status(self, runstate: str | None = None) -> dict[str, Any]:
        rs = runstate or self._runstate
        return self._run_json(["stampli", "--json", "status", rs, "auto"])

    def doctor(self, runstate: str | None = None) -> dict[str, Any]:
        rs = runstate or self._runstate
        return self._run_json(["stampli", "--json", "doctor", rs, "auto", "--no-progress"])

    def version(self) -> dict[str, Any]:
        return self._run_json(["stampli", "--json", "version"])

    def search_codebase(
        self,
        pattern: str,
        *,
        file_glob: str | None = None,
        max_matches: int = 20,
    ) -> list[dict[str, str]]:
        """Search codebase using ripgrep across configured search paths."""
        results: list[dict[str, str]] = []
        for search_path in self._search_paths:
            if not search_path.exists():
                continue
            args = ["rg", "--json", "-m", str(max_matches), "--no-heading"]
            if file_glob:
                args.extend(["-g", file_glob])
            args.extend([pattern, str(search_path)])

            code, stdout, _ = self._run(args, timeout=15)
            if code not in (0, 1):
                continue

            for line in stdout.strip().split("\n"):
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                    if entry.get("type") == "match":
                        match_data = entry["data"]
                        path_text = match_data.get("path", {}).get("text", "")
                        line_text = (match_data.get("lines", {}).get("text", "")).strip()
                        line_num = match_data.get("line_number", 0)
                        results.append(
                            {"file": path_text, "line": str(line_num), "text": line_text}
                        )
                except json.JSONDecodeError:
                    continue

            if len(results) >= max_matches:
                break

        log.info("Code search for %r: %d matches", pattern, len(results))
        return results[:max_matches]

    def search_export_logic(self, erp_system: str) -> list[dict[str, str]]:
        """Search for export validation logic specific to an ERP system."""
        patterns = {
            "GP": "PostExportValidation|GPExport|GreatPlainsExport",
            "INTACCT": "IntacctExport|SageExport|intacct.*export",
            "QBD": "QBDExport|QuickBooks.*Export",
            "SAP": "SAPExport|sapb1.*export",
            "NETSUITE": "NetSuiteExport|netsuite.*export",
            "BRIDGE": "BridgeDriver|bridge.*export",
        }
        pattern = patterns.get(erp_system, f"{erp_system}.*[Ee]xport")
        return self.search_codebase(pattern, file_glob="*.java")

    def search_field_mapping(self, erp_system: str, field_name: str = "") -> list[dict[str, str]]:
        """Search for field mapping definitions for an ERP system."""
        pattern = f"{erp_system}.*[Mm]apping|fieldMap.*{erp_system}"
        if field_name:
            pattern = f"{field_name}.*{erp_system}|{erp_system}.*{field_name}"
        return self.search_codebase(pattern)

    def check_runtime_available(self) -> bool:
        """Check if stampli CLI is available."""
        code, _, _ = self._run(["stampli", "--json", "version"])
        return code == 0

    def analyze_ticket_with_agent(
        self,
        ticket_key: str,
        summary: str,
        description: str,
        evidence_context: str,
    ) -> dict[str, Any]:
        """Route complex ticket analysis through Claude CLI (Tier 2+)."""
        if not self._claude_agent or not self._claude_agent.enabled or not self._claude_agent.health_check():
            return {"error": "claude agent not available", "fallback": True}
        return self._claude_agent.analyze_ticket(ticket_key, summary, description, evidence_context)

    def plan_resolution_with_agent(
        self,
        ticket_key: str,
        classification_summary: str,
        evidence_summary: str,
    ) -> dict[str, Any]:
        """Route resolution planning through Claude CLI (Tier 2+)."""
        if not self._claude_agent or not self._claude_agent.enabled or not self._claude_agent.health_check():
            return {"error": "claude agent not available", "fallback": True}
        return self._claude_agent.plan_resolution(ticket_key, classification_summary, evidence_summary)
