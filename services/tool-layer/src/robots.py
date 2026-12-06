"""Minimal RFC 9309 robots.txt matcher with ``*`` / ``$`` wildcard support (urllib's parser lacks them)."""

from __future__ import annotations

import re
from urllib.parse import urlparse


class RobotsRules:
    def __init__(self, text: str, agent: str) -> None:
        token = agent.split("/")[0].strip().lower()
        groups: list[tuple[list[str], list[tuple[bool, str]]]] = []
        agents: list[str] = []
        rules: list[tuple[bool, str]] = []
        in_rules = False
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            field, value = (p.strip() for p in line.split(":", 1))
            field = field.lower()
            if field == "user-agent":
                if in_rules:
                    groups.append((agents, rules))
                    agents, rules, in_rules = [], [], False
                agents.append(value.lower())
            elif field in {"allow", "disallow"}:
                in_rules = True
                rules.append((field == "allow", value))
        if agents:
            groups.append((agents, rules))

        specific = [r for a, r in groups if any(x != "*" and x in token for x in a)]
        wildcard = [r for a, r in groups if "*" in a]
        chosen = specific or wildcard
        self._rules: list[tuple[bool, re.Pattern[str], int]] = []
        for group in chosen:
            for allow, pattern in group:
                if not pattern:
                    continue  # empty Disallow == allow all
                self._rules.append((allow, self._compile(pattern), len(pattern)))

    @staticmethod
    def _compile(pattern: str) -> re.Pattern[str]:
        anchored = pattern.endswith("$")
        body = pattern[:-1] if anchored else pattern
        regex = "".join(".*" if ch == "*" else re.escape(ch) for ch in body)
        return re.compile("^" + regex + ("$" if anchored else ""))

    def can_fetch(self, url: str) -> bool:
        parts = urlparse(url)
        target = parts.path or "/"
        if parts.query:
            target += "?" + parts.query
        best_len = -1
        allowed = True
        for allow, regex, length in self._rules:
            if regex.match(target) and (length > best_len or (length == best_len and allow)):
                best_len, allowed = length, allow
        return allowed
