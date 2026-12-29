"""Download box covers for the board games that don't have one yet.

Usage:  py -I -X utf8 tools/covers_from_bgg.py "path\\to\\BGStatsExport.json" [--refresh]

Uses the BoardGameGeek picture address in the BG Stats export, and saves each cover as
data/boardgames/covers/<BoardGameGeek id>.jpg, shrunk to fit 450 x 450 pixels (Windows: it uses
PowerShell for that). Covers you already have are kept unless you pass --refresh.
A game id listed in data/boardgames/no_cover.txt, one per line, is skipped.
"""
import csv
import json
import subprocess
import sys
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "boardgames"
COVERS = DATA / "covers"
HOST = "https://cf.geekdo-images.com/"

RESIZE = r"""
Add-Type -AssemblyName System.Drawing
$codec = [System.Drawing.Imaging.ImageCodecInfo]::GetImageEncoders() | Where-Object { $_.MimeType -eq 'image/jpeg' }
$params = New-Object System.Drawing.Imaging.EncoderParameters 1
$params.Param[0] = New-Object System.Drawing.Imaging.EncoderParameter ([System.Drawing.Imaging.Encoder]::Quality, [long]82)
foreach ($line in Get-Content -LiteralPath $args[0] -Encoding UTF8) {
  $src, $dst = $line -split "`t"
  try {
    $img = [System.Drawing.Image]::FromFile($src)
    $k = [Math]::Min(1.0, 450.0 / [Math]::Max($img.Width, $img.Height))
    $w = [int][Math]::Round($img.Width * $k); $h = [int][Math]::Round($img.Height * $k)
    $bmp = New-Object System.Drawing.Bitmap $w, $h
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.Clear([System.Drawing.Color]::White)
    $g.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
    $g.PixelOffsetMode = [System.Drawing.Drawing2D.PixelOffsetMode]::HighQuality
    $g.DrawImage($img, 0, 0, $w, $h)
    $bmp.Save($dst, $codec, $params)
    $g.Dispose(); $bmp.Dispose(); $img.Dispose()
  } catch { Write-Output "Could not read $src" }
}
"""


def main():
    refresh = "--refresh" in sys.argv
    args = [a for a in sys.argv[1:] if a != "--refresh"]
    if len(args) != 1:
        raise SystemExit(__doc__)
    export = json.loads(Path(args[0]).read_text(encoding="utf-8-sig"))
    urls = {str(g["bggId"]): g.get("urlImage") or "" for g in export["games"]}
    skip = DATA / "no_cover.txt"
    skip = set(skip.read_text(encoding="utf-8").split()) if skip.exists() else set()
    COVERS.mkdir(exist_ok=True)
    have = {p.stem for p in COVERS.iterdir()}
    with open(DATA / "games.csv", encoding="utf-8-sig", newline="") as f:
        games = [g for g in csv.DictReader(f) if g["id"] not in skip and (refresh or g["id"] not in have)]
    todo = [g for g in games if urls.get(g["id"], "").startswith(HOST)]
    for g in games:
        if g not in todo:
            print(f"No picture in the export: {g['title']}")

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)

        def fetch(g):
            try:
                req = urllib.request.Request(urls[g["id"]], headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=60) as r:
                    (tmp / g["id"]).write_bytes(r.read())
                return True
            except OSError as e:
                print(f"Could not download {g['title']}: {e}")
                return False
        with ThreadPoolExecutor(6) as pool:
            got = [g for g, ok in zip(todo, pool.map(fetch, todo)) if ok]
        script = tmp / "resize.ps1"
        script.write_text(RESIZE, encoding="utf-8-sig")
        jobs = []
        for i in range(4):
            part = tmp / f"part{i}.txt"
            part.write_text("\n".join(f"{tmp / g['id']}\t{COVERS / (g['id'] + '.jpg')}" for g in got[i::4]), encoding="utf-8-sig")
            if got[i::4]:
                jobs.append(subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), str(part)]))
        for j in jobs:
            j.wait()
    print(f"{len(got)} downloaded, {len(list(COVERS.iterdir()))} covers in all.")


if __name__ == "__main__":
    main()
