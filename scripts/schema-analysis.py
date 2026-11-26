#!/usr/bin/env python3
"""Render pinned oasdiff findings without treating findings as a CI failure."""
import json
import subprocess
import sys


def run(*args):
    result = subprocess.run(args, text=True, capture_output=True, check=True)
    return json.loads(result.stdout or "[]")


def complex_changes(value, path=()):
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"allOf", "oneOf", "anyOf", "discriminator", "$ref"}:
                yield "/".join((*path, key))
            else:
                yield from complex_changes(child, (*path, key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from complex_changes(child, (*path, str(index)))


def main():
    old, new = sys.argv[1:]
    changes = run("oasdiff", "changelog", "-f", "json", old, new)
    if not isinstance(changes, list):
        raise ValueError("unexpected oasdiff result")
    diff = run("oasdiff", "diff", "-f", "json", old, new)
    breaking, uncertain = [], []
    for item in changes:
        level = str(item.get("level", "")).upper()
        identifier = str(item.get("id", ""))
        # A removed optional parameter can still be accepted by the server.
        if "parameter-removed" in identifier:
            target = uncertain
        elif identifier in {
            "request-body-enum-value-removed", "new-required-request-property-with-default",
            "request-property-became-required-with-default", "response-property-enum-value-added",
            "response-optional-property-removed",
        }:
            target = breaking
        elif level in ("3", "ERR", "ERROR"):
            target = breaking
        elif level in ("2", "WARN", "WARNING"):
            target = uncertain
        else:
            continue
        location = " ".join(str(item.get(k, "")) for k in ("operation", "path") if item.get(k))
        detail = item.get("text") or item.get("message") or identifier
        target.append(f"- `{location or identifier}` — {detail} ({identifier})")
    for path in sorted(set(complex_changes(diff))):
        uncertain.append(f"- `{path}` — изменение составной схемы: влияние требует ручной проверки.")
    print("## Совместимость контракта API\n")
    if breaking:
        print("**Потенциально ломающие изменения:**\n\n" + "\n".join(breaking) + "\n")
    if uncertain:
        print("**Требуют проверки:**\n\n" + "\n".join(uncertain) + "\n")
    if not breaking and not uncertain:
        print("Ломающие изменения по поддерживаемым правилам не обнаружены.\n")
    print("Покрытие ограничено проверками oasdiff: некоторые изменения, включая сложные композиции и влияние на сервер, могут требовать ручной проверки. Совместимость публичного API библиотеки оценивается отдельно.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        print(f"Schema analysis failed: {exc}", file=sys.stderr)
        sys.exit(1)
