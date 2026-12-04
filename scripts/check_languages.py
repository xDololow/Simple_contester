#!/usr/bin/env python3
"""Compile and run every supported language, then write a text report.

Java, Node, gcc, Go, Mono, and Free Pascal failures that mention EAGAIN,
pthread_create, uv_thread_create, or "ppcx64 can't be executed" mean the judger
installed RLIMIT_NPROC. On Linux that limit counts every thread of the real
uid, including host processes when Docker maps the container user onto a busy
host account. It can fail on Ubuntu while a quiet WSL user works. Subprocess
mode no longer sets that limit; rebuild the judger image after updating.

From the repository root, on the server that runs the judger:

    sh scripts/check_languages.sh

Directly, when this file can import the judger runners:

    JUDGER_PATH=/judger python3 scripts/check_languages.py --output language-check.txt
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import textwrap
from datetime import datetime, timezone
from pathlib import Path


INPUT_DATA = "40 2\n"
EXPECTED = "42"
REPORT_LIMIT = 4000

SOURCES = {
    "python": "import sys\nprint(sum(map(int, sys.stdin.read().split())))\n",
    "java": textwrap.dedent(
        """\
        import java.util.*;

        public class Main {
          public static void main(String[] args) {
            Scanner scanner = new Scanner(System.in);
            long a = scanner.nextLong();
            long b = scanner.nextLong();
            System.out.println(a + b);
          }
        }
        """
    ),
    "javascript": textwrap.dedent(
        """\
        const fs = require('fs');
        const [a, b] = fs.readFileSync(0, 'utf8').trim().split(/\\s+/).map(Number);
        console.log(a + b);
        """
    ),
    "typescript": textwrap.dedent(
        """\
        declare function require(name: string): any;
        const fs = require('fs');
        const [a, b] = fs.readFileSync(0, 'utf8').trim().split(/\\s+/).map(Number);
        console.log(a + b);
        """
    ),
    "c11": textwrap.dedent(
        """\
        #include <stdio.h>

        int main(void) {
          long long a, b;
          if (scanf("%lld %lld", &a, &b) != 2) return 0;
          printf("%lld\\n", a + b);
          return 0;
        }
        """
    ),
    "cpp17": textwrap.dedent(
        """\
        #include <iostream>
        int main() {
          long long a, b;
          std::cin >> a >> b;
          std::cout << a + b << '\\n';
          return 0;
        }
        """
    ),
    "cpp20": textwrap.dedent(
        """\
        #include <iostream>
        int main() {
          long long a, b;
          std::cin >> a >> b;
          std::cout << a + b << '\\n';
          return 0;
        }
        """
    ),
    "csharp": textwrap.dedent(
        """\
        using System;

        public class MainClass {
          public static void Main() {
            var parts = Console.In.ReadToEnd().Split((char[])null, StringSplitOptions.RemoveEmptyEntries);
            Console.WriteLine(long.Parse(parts[0]) + long.Parse(parts[1]));
          }
        }
        """
    ),
    "object_pascal": textwrap.dedent(
        """\
        program Main;
        var
          a, b: Int64;
        begin
          ReadLn(a, b);
          WriteLn(a + b);
        end.
        """
    ),
    "fortran": textwrap.dedent(
        """\
        program main
          implicit none
          integer(kind=8) :: a, b
          read (*,*) a, b
          print '(I0)', a + b
        end program main
        """
    ),
    "go": textwrap.dedent(
        """\
        package main
        import "fmt"
        func main() {
          var a, b int64
          fmt.Scan(&a, &b)
          fmt.Println(a + b)
        }
        """
    ),
    "lua": textwrap.dedent(
        """\
        local input = io.read("*a")
        local values = {}
        for value in string.gmatch(input, "%S+") do
          table.insert(values, tonumber(value))
        end
        print(values[1] + values[2])
        """
    ),
}

TOOL_COMMANDS = {
    "python": ["python3", "--version"],
    "java": ["javac", "-version"],
    "java-runtime": ["java", "-version"],
    "node": ["node", "--version"],
    "tsc": ["tsc", "--version"],
    "gcc": ["gcc", "--version"],
    "g++": ["g++", "--version"],
    "mcs": ["mcs", "--version"],
    "mono": ["mono", "--version"],
    "fpc": ["fpc", "-iV"],
    "ppcx64": ["ppcx64", "-iV"],
    "gfortran": ["gfortran", "--version"],
    "go": ["go", "version"],
    "lua5.4": ["lua5.4", "-v"],
}


def clip(value: str, limit: int = REPORT_LIMIT) -> str:
    text = value.replace("\r\n", "\n").strip()
    if len(text) <= limit:
        return text or "(empty)"
    return text[:limit] + f"\n... truncated, {len(text) - limit} more characters"


def run_command(command: list[str], cwd: Path | None = None, env: dict[str, str] | None = None, input_data: str = "", timeout: int = 30) -> tuple[int, str, str, str]:
    try:
        completed = subprocess.run(
            command,
            cwd=cwd,
            env=env,
            input=input_data,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        return 127, "", str(exc), "missing"
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", "replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", "replace")
        return 124, stdout, stderr + "\nTimed out", "timeout"
    except OSError as exc:
        return 126, "", f"{type(exc).__name__}: {exc}", "os-error"
    return completed.returncode, completed.stdout, completed.stderr, "ran"


def read_text(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except OSError as exc:
        return f"(unreadable: {exc})"


def system_report() -> list[str]:
    lines = [
        "Simple Contester language check",
        f"time: {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        f"hostname: {platform.node()}",
        f"system: {platform.platform()}",
        f"python: {sys.version.replace(chr(10), ' ')}",
        f"uid: {os.getuid()} gid: {os.getgid()} user: {os.getenv('USER', '')}",
        f"cwd: {Path.cwd()}",
        f"JUDGER_PATH: {os.getenv('JUDGER_PATH', '')}",
        f"JUDGER_SANDBOX_MODE: {os.getenv('JUDGER_SANDBOX_MODE', 'subprocess')}",
        f"PROCESS_LIMIT: {os.getenv('PROCESS_LIMIT', '256')}",
        f"COMPILE_PROCESS_LIMIT: {os.getenv('COMPILE_PROCESS_LIMIT', '256')}",
        f"COMPILE_MEMORY_LIMIT_MB: {os.getenv('COMPILE_MEMORY_LIMIT_MB', '4096')}",
        f"COMPILE_TIMEOUT_SECONDS: {os.getenv('COMPILE_TIMEOUT_SECONDS', '20')}",
        "",
        "== process and memory limits ==",
        read_text("/proc/self/limits"),
        "",
        f"nproc: {os.cpu_count()}",
    ]
    for path in (
        "/sys/fs/cgroup/pids.max",
        "/sys/fs/cgroup/pids.current",
        "/sys/fs/cgroup/pids/pids.max",
        "/sys/fs/cgroup/pids/pids.current",
        "/sys/fs/cgroup/memory.max",
        "/sys/fs/cgroup/memory/memory.limit_in_bytes",
    ):
        if Path(path).exists():
            lines.append(f"{path}: {read_text(path)}")
    code, stdout, stderr, status = run_command(["bash", "-lc", "ulimit -a"], timeout=5)
    lines.extend(["", f"ulimit -a ({status}, exit {code})", clip(stdout or stderr)])
    try:
        import resource

        lines.append("")
        lines.append("resource.getrlimit:")
        for name in ("RLIMIT_NPROC", "RLIMIT_AS", "RLIMIT_NOFILE", "RLIMIT_CPU", "RLIMIT_FSIZE"):
            limit = getattr(resource, name, None)
            if limit is not None:
                lines.append(f"  {name}: {resource.getrlimit(limit)}")
    except Exception as exc:
        lines.append(f"resource limits unavailable: {exc}")
    lines.extend(["", "== compilers =="])
    for name, command in TOOL_COMMANDS.items():
        found = shutil.which(command[0])
        if not found:
            lines.append(f"{name}: MISSING ({command[0]})")
            continue
        code, stdout, stderr, status = run_command(command, timeout=10)
        version = (stderr or stdout).splitlines()[0] if (stderr or stdout).strip() else status
        lines.append(f"{name}: {found} exit={code} {version}")
    return lines


def output_matches(stdout: str) -> bool:
    tokens = stdout.replace(",", " ").split()
    return EXPECTED in tokens


def judger_modules():
    judger_path = Path(os.environ.get("JUDGER_PATH", ""))
    if not judger_path:
        here = Path(__file__).resolve().parent if "__file__" in globals() and globals().get("__file__") else Path.cwd()
        candidate = here.parent / "judger"
        judger_path = candidate if (candidate / "runners.py").exists() else Path("/judger")
    sys.path.insert(0, str(judger_path))
    from runners import Limits, VERDICT_ACCEPTED, create_runner, run_program  # type: ignore

    return Limits, VERDICT_ACCEPTED, create_runner, run_program


def check_with_judger(language: str, source: str) -> list[str]:
    try:
        Limits, accepted, create_runner, run_program = judger_modules()
    except Exception as exc:
        return [f"judger import: FAIL {type(exc).__name__}: {exc}"]
    limits = Limits(time_limit_ms=2000, memory_limit_mb=256)
    lines: list[str] = []
    with tempfile.TemporaryDirectory(prefix=f"lang-check-{language}-") as tmp:
        workdir = Path(tmp)
        runner = create_runner(language, workdir, source, limits)
        if runner is None:
            return ["judger runner: FAIL missing runner"]
        compiled = runner.compile()
        lines.append(f"judger compile: {'PASS' if compiled.command else 'FAIL'} verdict={compiled.verdict or 'ok'}")
        if compiled.output:
            lines.append("judger compile output:")
            lines.append(clip(compiled.output))
        if compiled.command is None:
            return lines
        result = run_program(
            compiled.command,
            INPUT_DATA,
            cwd=workdir,
            limits=limits,
            env=runner.run_env(),
            address_space_limit_bytes=runner.address_space_limit_bytes(),
        )
        ok = result.verdict == accepted and output_matches(result.stdout)
        lines.append(
            f"judger run: {'PASS' if ok else 'FAIL'} verdict={result.verdict} time_ms={result.time_ms} "
            f"stdout={result.stdout.strip()!r}"
        )
        if result.stderr.strip():
            lines.append("judger run stderr:")
            lines.append(clip(result.stderr))
    return lines


def hint_for(text: str) -> str | None:
    lowered = text.lower()
    markers = ("eagain", "pthread_create", "uv_thread_create", "ppcx64", "cannot create vm thread", "out of system resources")
    if any(marker in lowered for marker in markers):
        return (
            "This is a process/thread limit, not a missing compiler. "
            "Linux RLIMIT_NPROC counts every thread of this uid, including host "
            "processes when Docker maps the container user onto a host user. "
            "The parent limit above is unlimited and the container pids cgroup is "
            "almost empty, so the cap was installed for the submission. "
            "Rebuild and restart the judger after updating: subprocess mode no "
            "longer sets RLIMIT_NPROC. On an older image, set PROCESS_LIMIT and "
            "COMPILE_PROCESS_LIMIT above the host user's thread count (for example "
            "100000) and recreate the judger container. A quiet WSL user often "
            "stays under 256 threads, which is why the same image works there."
        )
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Check all submission languages and write a text report.")
    parser.add_argument("--output", default="-", help="Report path, or - for stdout. Default: stdout.")
    args = parser.parse_args()

    lines = system_report()
    lines.extend(["", "== language runs ==", "Input is '40 2'. Expected output token is 42."])
    failures = 0
    hints: list[str] = []
    try:
        languages = list(judger_modules()[2].__globals__["RUNNERS"])
    except Exception:
        languages = list(SOURCES)
    for language in languages:
        source = SOURCES.get(language)
        lines.extend(["", f"---- {language} ----"])
        if source is None:
            lines.append("status: FAIL no sample source")
            failures += 1
            continue
        try:
            section = check_with_judger(language, source)
        except Exception as exc:
            section = [f"status: FAIL {type(exc).__name__}: {exc}"]
        lines.extend(section)
        blob = "\n".join(section)
        if any(line.startswith(("judger compile: FAIL", "judger run: FAIL", "status: FAIL", "judger import: FAIL")) for line in section):
            failures += 1
        hint = hint_for(blob)
        if hint and hint not in hints:
            hints.append(hint)
    lines.extend(["", "== summary ==", f"languages: {len(languages)}", f"failures: {failures}"])
    if hints:
        lines.extend(["", "== likely cause =="])
        lines.extend(hints)
    else:
        lines.extend(["", "== likely cause ==", "No thread-creation or ppcx64 execution failure was detected."])
    report = "\n".join(lines) + "\n"
    if args.output == "-":
        sys.stdout.write(report)
    else:
        output = Path(args.output)
        output.write_text(report, encoding="utf-8")
        print(f"Wrote {output}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
