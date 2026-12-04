"""One-command brief build for the cloud morning routine (added 2026-10-29;
gates + text output + self-contained fpdf2 added 2026-12-03).

    python3 build_pdf.py content.json "PubCo Brief (MM.DD.YY).pdf" --prior prior.txt
    python3 build_pdf.py content.json "PubCo Brief (MM.DD.YY).pdf" --no-prior

content.json holds the render kwargs (JSON lists stand in for tuples); every
Executive Summary item carries its event date as a 4th element "YYYY-MM-DD".
--prior is yesterday's brief text (for the repeat check); --no-prior must be
said out loud when it could not be read. --run-date YYYY-MM-DD is for tests;
the routine never passes it (the window is computed from today's Pacific date).

Order: content gates (brief_gates) -> plain text (the Google Doc) -> PDF.
Status lines, one per step:
    GATE_FAIL: <problem>          (one line each, exit 2; nothing is written -
                                   fix content.json and re-run)
    TXT_OK chars=N txt=<out>.txt  (upload THIS file's text as the Google Doc)
    PDF_OK pages=N bytes=M pdf=<out> b64=<out>.b64
 or PDF_FAIL: <reason>            (exit 1; ship the Doc alone, never hand-roll)
"""
import base64
import datetime as dt
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
VENDOR = os.path.normpath(os.path.join(HERE, "..", "..", "vendor"))


def _import_fpdf():
    # ponytail: the cloud image ships a broken system `cryptography` (no _cffi_backend)
    # that panics instead of raising ImportError; fpdf2 only wants it for PDF signing,
    # which the brief never uses. Blocking it makes fpdf2 take its ImportError path.
    sys.modules.setdefault("cryptography", None)
    try:
        import fpdf  # noqa: F401
        return
    except ImportError:
        pass
    # No install step needed: the renderer repo vendors fpdf2 + deps as wheels, and
    # pure-python wheels import straight from the zip. Pillow (compiled) is optional
    # for fpdf2 and unused by the brief. This replaced the environment setup script,
    # which installed for the wrong Python (3.13 pip vs 3.11 python3, 12.03 run).
    sys.path[:0] = sorted(glob.glob(os.path.join(VENDOR, "*.whl")))
    try:
        import fpdf  # noqa: F401,F811
    except ImportError:
        raise RuntimeError("fpdf2 unavailable: not installed and no vendor/ wheels at "
                           + VENDOR)


def _today_pacific():
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo("America/Los_Angeles")).date()
    except Exception:  # no tz database: UTC-8 is within an hour of Pacific
        return (dt.datetime.utcnow() - dt.timedelta(hours=8)).date()


def _parse_args(argv):
    args = argv[1:]
    opts = {"prior": None, "no_prior": False, "run_date": None}
    pos = []
    while args:
        a = args.pop(0)
        if a == "--prior" and args:
            opts["prior"] = args.pop(0)
        elif a == "--no-prior":
            opts["no_prior"] = True
        elif a == "--run-date" and args:
            opts["run_date"] = dt.date.fromisoformat(args.pop(0))
        else:
            pos.append(a)
    if len(pos) != 2 or (opts["prior"] is None) == (not opts["no_prior"]):
        raise SystemExit("usage: build_pdf.py content.json out.pdf "
                         "(--prior prior.txt | --no-prior) [--run-date YYYY-MM-DD]")
    return pos[0], pos[1], opts


def main(argv):
    try:
        content_path, out, opts = _parse_args(argv)
    except SystemExit as e:
        print("PDF_FAIL: %s" % e)
        return 1
    from brief_gates import check
    from brief_model import assert_single_coverage
    from brief_text import render_brief_text

    txt_out = os.path.splitext(out)[0] + ".txt"
    try:  # any malformed input -> a fixable GATE_FAIL line, never a traceback
        with open(content_path, encoding="utf-8") as f:
            content = json.load(f)
        prior_text = None
        if opts["prior"]:
            with open(opts["prior"], encoding="utf-8") as f:
                prior_text = f.read()
        problems = check(content, opts["run_date"] or _today_pacific(), prior_text)
        try:
            assert_single_coverage(content["exec_items"], content["sections"])
        except ValueError as e:
            problems.append(str(e))
        if not problems:
            text = render_brief_text(**content)
    except Exception as e:
        problems = ["malformed brief.json or prior file: %s: %s" % (type(e).__name__, e)]
    if problems:
        for p in problems:
            print("GATE_FAIL: " + p)
        return 2

    # Re-runs after a content fix overwrite the previous build (cloud /tmp only).
    for stale in (txt_out, out, out + ".b64"):
        if os.path.exists(stale):
            os.remove(stale)
    with open(txt_out, "w", encoding="utf-8") as f:
        f.write(text)
    print("TXT_OK chars=%d txt=%s" % (len(text), txt_out))

    try:
        _import_fpdf()
        from brief_pdf import render_brief_pdf, save_brief_pdf
        pdf = render_brief_pdf(**content)
        save_brief_pdf(pdf, out)
        with open(out, "rb") as f:
            data = f.read()
        if not data.startswith(b"%PDF") or b"%%EOF" not in data[-64:]:
            raise RuntimeError("written file is not a complete PDF")
        b64 = base64.b64encode(data).decode("ascii")
        with open(out + ".b64", "w", encoding="ascii") as f:
            f.write(b64)
    except Exception as e:  # any failure -> one loud line, never a hand-rolled PDF
        print("PDF_FAIL: %s: %s" % (type(e).__name__, e))
        return 1
    print("PDF_OK pages=%d bytes=%d pdf=%s b64=%s.b64"
          % (pdf.pages_count, len(data), out, out))
    return 0


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    sys.exit(main(sys.argv))
