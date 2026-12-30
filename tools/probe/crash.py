"""The stack of each crash report here."""
import json
import pathlib

for f in sorted((pathlib.Path.home() / "Library/Logs/DiagnosticReports").glob("*.ips"))[-3:]:
    head, _, body = f.read_text(errors="replace").partition("\n")
    r = json.loads(body)
    print("=====", f.name, r.get("exception"), r.get("termination"), r.get("asi"))
    images = r["usedImages"]
    for i, t in enumerate(r["threads"]):
        if t.get("triggered"):
            for fr in t["frames"][:45]:
                print("  ", images[fr["imageIndex"]].get("name"), fr.get("symbol"), fr.get("symbolLocation"))
