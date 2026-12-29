"""Command-line interface for PII Vault."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pii_vault.engine import ExportBlocked, add_missed_item, export_file, restore_file, scan_file
from pii_vault.passphrase import resolve_passphrase
from pii_vault.review import load_review, save_review
from pii_vault.server import serve


GUI_INSTALL_HINT = (
    "The desktop GUI requires PySide6-Essentials. Install it with: pip install 'pii-vault[gui]'"
)


def _default_review_path(source: Path) -> Path:
    return source.with_suffix(source.suffix + ".review.json")


def _default_output_path(source: Path, permanent: bool = False) -> Path:
    tag = "masked" if permanent else "pseudonymised"
    return source.with_name(f"{source.stem}.{tag}{source.suffix}")


def _default_map_path(source: Path) -> Path:
    return source.with_name(f"{source.stem}.pii-map.json")


def _default_restore_path(source: Path) -> Path:
    stem = source.stem.replace(".pseudonymised", "")
    return source.with_name(f"{stem}.restored{source.suffix}")


def _export_after_check(args: argparse.Namespace, *export_args, mode: str):
    """Export, and let a person decide when personal data may remain."""
    try:
        return export_file(*export_args, mode=mode, confirmed=args.export_anyway)
    except ExportBlocked as blocked:
        if not sys.stdin.isatty():
            raise
        print("Export stopped, because personal data may remain:")
        for reason in blocked.reasons:
            print(f"  - {reason}")
        answer = input("Type 'export anyway' if you have checked this, or press Enter to stop: ")
        if answer.strip().lower() != "export anyway":
            raise
    return export_file(*export_args, mode=mode, confirmed=True)


def cmd_scan(args: argparse.Namespace) -> int:
    source = Path(args.source)
    session = scan_file(source)
    review_path = Path(args.out) if args.out else _default_review_path(source)
    passphrase = resolve_passphrase(required=True, prompt="Passphrase for the review file: ", confirm=True)
    save_review(session, review_path, passphrase or "")
    print(f"Found {len(session.detections)} unique item(s). Review file: {review_path}")
    print("The review file is encrypted. Keep the passphrase; it is not stored in the file.")
    for warning in session.warnings:
        print(f"Warning: {warning}")
    for item in session.detections:
        flag = "accept" if item.accepted else "reject"
        print(f"  [{flag}] {item.type:12} {item.value}  ({item.count}×, {', '.join(item.locations)})")
    print("Use the local UI to accept or reject items, or export with --reject / --add.")
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    source = Path(args.source)
    permanent = bool(getattr(args, "permanent", False))
    passphrase = None
    if args.review:
        passphrase = resolve_passphrase(required=True, prompt="Passphrase for the review file: ")
        session = load_review(args.review, passphrase)
        if session.plaintext_warning:
            print(f"Warning: {session.plaintext_warning}")
    else:
        session = scan_file(source)
        if not args.yes:
            print("No review file given. Re-run with --review after checking detections, or pass --yes to accept all.")
            return 2
    if permanent:
        print("Permanent-mask mode cannot be undone. No mapping file will be written.")
    else:
        passphrase = resolve_passphrase(required=True, prompt="Passphrase for the mapping file: ", confirm=True)
    for value in args.add or []:
        add_missed_item(session, value, args.add_type)
    for value in args.reject or []:
        for item in session.detections:
            if item.value == value:
                item.accepted = False
    destination = Path(args.out) if args.out else _default_output_path(source, permanent)
    mapping_path = None if permanent else (Path(args.map) if args.map else _default_map_path(source))
    mapping = _export_after_check(
        args,
        source,
        destination,
        mapping_path,
        session,
        passphrase or "",
        mode="permanent-mask" if permanent else "pseudonymise",
    )
    print(f"Wrote {destination}")
    if mapping is None:
        print("Permanent-mask export complete. The originals cannot be restored.")
    else:
        print(f"Wrote encrypted mapping file {mapping_path} ({len(mapping.entries)} entries). Keep this file local.")
    for warning in session.warnings:
        print(f"Warning: {warning}")
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    source = Path(args.source)
    destination = Path(args.out) if args.out else _default_restore_path(source)
    from pii_vault.mapping import mapping_is_encrypted
    from pii_vault.maskmode import is_permanently_masked

    if is_permanently_masked(source, args.map):
        restore_file(source, destination, args.map, None)
    if not args.map:
        raise ValueError("A mapping file is required to restore a pseudonymised document.")
    encrypted = mapping_is_encrypted(args.map)
    passphrase = resolve_passphrase(
        required=encrypted,
        prompt="Passphrase for the mapping file: ",
    )
    mapping = restore_file(source, destination, args.map, passphrase)
    if mapping.plaintext_warning:
        print(f"Warning: {mapping.plaintext_warning}")
    for warning in mapping.restore_warnings:
        print(f"Note: {warning}")
    print(f"Wrote {destination}")
    return 0


def cmd_pseudonymise(args: argparse.Namespace) -> int:
    source = Path(args.source)
    permanent = bool(getattr(args, "permanent", False))
    passphrase = None
    session = scan_file(source)
    if args.review:
        passphrase = resolve_passphrase(required=True, prompt="Passphrase for the review file: ")
        session = load_review(args.review, passphrase)
        if session.plaintext_warning:
            print(f"Warning: {session.plaintext_warning}")
    elif not args.yes:
        passphrase = resolve_passphrase(required=True, prompt="Passphrase for the review file: ", confirm=True)
        review_path = _default_review_path(source)
        save_review(session, review_path, passphrase or "")
        print(f"Review required before export. Open {review_path} or run: pii-vault serve")
        print("To accept every detection without review, pass --yes.")
        return 2
    if not permanent:
        passphrase = resolve_passphrase(required=True, prompt="Passphrase for the mapping file: ", confirm=True)
    if permanent:
        print("Permanent-mask mode cannot be undone. No mapping file will be written.")
    destination = Path(args.out) if args.out else _default_output_path(source, permanent)
    mapping_path = None if permanent else (Path(args.map) if args.map else _default_map_path(source))
    mapping = _export_after_check(
        args,
        source,
        destination,
        mapping_path,
        session,
        None if permanent else (passphrase or ""),
        mode="permanent-mask" if permanent else "pseudonymise",
    )
    print(f"Wrote {destination}")
    if mapping is None:
        print("Permanent-mask export complete. The originals cannot be restored.")
    else:
        print(f"Wrote encrypted mapping file {mapping_path} ({len(mapping.entries)} entries). Keep this file local.")
    for warning in session.warnings:
        print(f"Warning: {warning}")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    serve(host=args.host, port=args.port, open_browser=not args.no_browser)
    return 0


def _add_export_anyway(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--export-anyway",
        action="store_true",
        help="Write the file even if personal data may remain. Use only after a person has checked it",
    )


def cmd_gui(args: argparse.Namespace) -> int:
    try:
        from pii_vault.gui import run_gui
    except ImportError:
        print(GUI_INSTALL_HINT, file=sys.stderr)
        return 1
    return run_gui()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pii-vault",
        description="Offline pseudonymisation for .docx, .pdf, and .txt documents.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="Detect personal data and write an encrypted review file.")
    scan.add_argument("source")
    scan.add_argument("-o", "--out", help="Review JSON path")
    scan.set_defaults(func=cmd_scan)

    export = sub.add_parser("export", help="Apply accepted detections and write an encrypted mapping file.")
    export.add_argument("source")
    export.add_argument("--review", help="Review JSON from scan")
    export.add_argument("-o", "--out", help="Pseudonymised output path")
    export.add_argument("--map", help="Mapping file path")
    export.add_argument("--yes", action="store_true", help="Accept all detections without a review file")
    export.add_argument("--add", action="append", help="Add a missed value")
    export.add_argument("--add-type", default="CUSTOM")
    export.add_argument("--reject", action="append", help="Reject a detected value")
    export.add_argument(
        "--permanent",
        action="store_true",
        help="Permanently mask accepted values and write no mapping file",
    )
    _add_export_anyway(export)
    export.set_defaults(func=cmd_export)

    restore = sub.add_parser("restore", help="Restore original values from a local mapping file.")
    restore.add_argument("source")
    restore.add_argument("--map", help="Mapping file created at export")
    restore.add_argument("-o", "--out", help="Restored output path")
    restore.set_defaults(func=cmd_restore)

    pseudo = sub.add_parser("pseudonymise", help="Scan and export. Requires --review or --yes.")
    pseudo.add_argument("source")
    pseudo.add_argument("--review")
    pseudo.add_argument("-o", "--out")
    pseudo.add_argument("--map")
    pseudo.add_argument("--yes", action="store_true")
    pseudo.add_argument("--permanent", action="store_true")
    _add_export_anyway(pseudo)
    pseudo.set_defaults(func=cmd_pseudonymise)

    serve_cmd = sub.add_parser("serve", help="Open the local review interface on 127.0.0.1.")
    serve_cmd.add_argument("--host", default="127.0.0.1")
    serve_cmd.add_argument("--port", type=int, default=8765)
    serve_cmd.add_argument("--no-browser", action="store_true")
    serve_cmd.set_defaults(func=cmd_serve)

    gui_cmd = sub.add_parser(
        "gui",
        help="Open the native desktop window. No local server or browser.",
    )
    gui_cmd.set_defaults(func=cmd_gui)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    if argv is None and getattr(sys, "frozen", False) and len(sys.argv) == 1:
        argv = ["gui"]
    args = parser.parse_args(argv)
    if getattr(args, "host", "127.0.0.1") not in {"127.0.0.1", "localhost"}:
        print("The local interface binds only to 127.0.0.1 or localhost.", file=sys.stderr)
        return 2
    try:
        return args.func(args)
    except ExportBlocked as exc:
        print("Error: export stopped. No file was written, because personal data may remain:", file=sys.stderr)
        for reason in exc.reasons:
            print(f"  - {reason}", file=sys.stderr)
        print("Check the document. Then repeat the command with --export-anyway.", file=sys.stderr)
        return 3
    except Exception as exc:  # noqa: BLE001 - CLI surface
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
