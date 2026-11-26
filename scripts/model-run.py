#!/usr/bin/env python3
"""Run an agent or summary with bounded, isolated model fallbacks."""
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path


def retryable(text):
    return bool(re.search(r"(?:\b(?:429|500|502|503|504|529)\b|rate.limit|overloaded|model.{0,40}(?:unavailable|not found|not available)|timed?\s*out)", text, re.I))


def main():
    mode, inputs = sys.argv[1:]
    inputs = Path(inputs)
    prefix = "AGENT" if mode == "agent" else "SUMMARY"
    models = [s.strip() for s in os.environ[f"{prefix}_MODELS"].split(",") if s.strip()]
    if not models or not os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        raise RuntimeError("missing model list or proxy token")
    deadline = time.monotonic() + int(os.environ[f"{prefix}_TIMEOUT_SECONDS"])
    for index, model in enumerate(models):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        env = dict(os.environ, ANTHROPIC_MODEL=model)
        if mode == "agent":
            # This is a fresh, disposable clone owned by this run.
            subprocess.run(["git", "reset", "--hard", "HEAD"], check=True, stdout=subprocess.DEVNULL)
            subprocess.run(["git", "clean", "-fd"], check=True, stdout=subprocess.DEVNULL)
            for filename in ("report.md", "status"):
                (inputs / filename).unlink(missing_ok=True)
            prompt = "Обработай дельту по инструкциям в CLAUDE.md. Запиши отчёт и статус."
            cmd = ["claude", "-p", "--dangerously-skip-permissions", "--max-turns", os.environ.get("AGENT_MAX_TURNS", "40"), "--output-format", "json", prompt]
            data = None
        else:
            prompt = ("Кратко по-русски опиши только подтверждённые изменения контракта API по двум версиям схемы и diff. "
                      "Группируй по операциям и моделям; не выдумывай намерения или поведение сервера. "
                      "Если изменились только документация или форматирование, сообщи, что контракт не изменился. "
                      "Не описывай изменения кода библиотек.\n\n")
            data = prompt + "СТАРАЯ СХЕМА:\n" + (inputs / "old.yaml").read_text() + "\nНОВАЯ СХЕМА:\n" + (inputs / "schema.yaml").read_text() + "\nDIFF:\n" + (inputs / "schema.diff").read_text()
            cmd = ["claude", "-p", "--output-format", "json"]
        try:
            process = subprocess.Popen(cmd, stdin=subprocess.PIPE if data is not None else subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
                                       cwd=str(inputs) if mode == "summary" else None, start_new_session=True)
            try:
                stdout, stderr = process.communicate(input=data, timeout=remaining / (len(models) - index))
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()
                raise
            result = subprocess.CompletedProcess(cmd, process.returncode, stdout, stderr)
        except subprocess.TimeoutExpired:
            print(f"{prefix}: model {model} timed out", file=sys.stderr)
            continue
        try:
            payload = json.loads(result.stdout)
            valid = isinstance(payload, dict) and payload.get("is_error") is False and isinstance(payload.get("result"), str) and bool(payload["result"].strip())
        except (ValueError, TypeError):
            payload, valid = {}, False
        if result.returncode == 0 and valid:
            if mode == "summary":
                (inputs / "summary.md").write_text(payload["result"].strip() + "\n")
                return
            if (inputs / "status").is_file() and (inputs / "status").read_text().strip() == "success" and (inputs / "report.md").is_file() and (inputs / "report.md").stat().st_size:
                return
            # A deliberate failed status is a domain decision, not a model outage.
            raise RuntimeError("agent did not report successful completion")
        message = result.stderr + "\n" + result.stdout
        print(f"{prefix}: model {model} failed (exit {result.returncode})", file=sys.stderr)
        if not retryable(message) and (result.returncode != 0 or payload.get("is_error")):
            raise RuntimeError("non-retryable model or infrastructure error")
        # Malformed responses are retryable; never log potentially sensitive output.
    raise RuntimeError(f"{prefix.lower()} models exhausted or deadline reached")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
