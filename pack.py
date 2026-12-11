"""builds dist/chess-coach.mcpb, the one-click Claude Desktop extension.
a .mcpb is a zip with manifest.json at the root. run with: python3 pack.py"""

import glob
import json
import os
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
FILES = ["manifest.json", "pyproject.toml", "server.py", "report.py", "icon.png", "LICENSE", "README.md",
         *glob.glob("openings/*.tsv", root_dir=HERE), *glob.glob("pieces/merida/*.svg", root_dir=HERE)]


def main():
    manifest = json.load(open(os.path.join(HERE, "manifest.json")))
    for f in (manifest["server"]["entry_point"], manifest["icon"]):
        assert f in FILES, f"manifest points at {f}, which isn't packed"
    assert len(FILES) == 7 + 5 + 12, "missing opening or piece files"

    out = os.path.join(HERE, "dist", f"{manifest['name']}.mcpb")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(FILES):
            z.write(os.path.join(HERE, f), f)
    print(f"{out}  ({os.path.getsize(out) // 1024} KB, {len(FILES)} files, v{manifest['version']})")


if __name__ == "__main__":
    main()
