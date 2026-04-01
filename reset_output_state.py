import argparse
import os
import sys
from pathlib import Path


def resolve_output_dir(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()

    env_value = os.getenv("FILE_OUTPUT_DIR", "output").strip() or "output"
    output_path = Path(env_value)
    if output_path.is_absolute():
        return output_path
    return (Path(__file__).resolve().parent / output_path).resolve()


def collect_targets(output_dir: Path) -> list[Path]:
    if not output_dir.exists():
        return []

    targets: list[Path] = []
    for path in output_dir.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in {".json", ".md"}:
            continue
        targets.append(path)
    return sorted(targets)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output-dir", dest="output_dir")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    output_dir = resolve_output_dir(args.output_dir)
    targets = collect_targets(output_dir)

    print(f"Output directory: {output_dir}")
    print(f"Matched files: {len(targets)}")

    if not targets:
        return 0

    for path in targets:
        print(path)

    if args.dry_run:
        return 0

    removed = 0
    for path in targets:
        path.unlink(missing_ok=True)
        removed += 1

    print(f"Removed files: {removed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
