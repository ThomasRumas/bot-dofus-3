#!/usr/bin/env python3
"""Builds the labelling page for the harvest graphics.

Writes an HTML page next to the PNGs exported by tools/sprite-export: one row per gfx_id
used on the map bundles, its sprite, what the distribution matcher guessed for it, and a
field to type the resource (id or name, with type-ahead). The page's "Download labels.csv"
button gives the rows to feed to bot_dofus_3.services.map_resources.apply_gfx_overrides.

usage: uv run python tools/sprite-export/build_page.py <db> <sprite-dir> <out.html>
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

CSS = """
body{font:14px/1.4 system-ui;margin:24px;background:#111;color:#ddd}
h1{font-size:18px}h2{font-size:16px;margin-top:32px}
table{border-collapse:collapse}td{padding:6px 10px;border-bottom:1px solid #333;vertical-align:middle}
img{display:block;background:#222;border-radius:4px;image-rendering:pixelated}
.no{width:64px;height:64px;background:#222;border-radius:4px;display:flex;align-items:center;justify-content:center;color:#777;font-size:11px}
input{width:280px;padding:4px;background:#1b1b1b;color:#eee;border:1px solid #444;border-radius:4px}
.mono{font-family:ui-monospace,monospace;color:#999}
button{padding:8px 14px;background:#2d6cdf;color:#fff;border:0;border-radius:6px;cursor:pointer}
#grid td{border:0;text-align:center;width:120px}
"""

JS = """
const out=[];
function rec(g){const i=document.getElementById('l'+g);out[g]=[i.value.trim(),i.value];i.style.borderColor='#2d6cdf';}
function save(){localStorage.setItem('gfxlabels',JSON.stringify(out));}
function load(){const s=JSON.parse(localStorage.getItem('gfxlabels')||'{}');for(const g in s){const i=document.getElementById('l'+g);if(i){i.value=s[g][0];i.style.borderColor='#2d6cdf';}}}
function download(){
 const rows=[['gfx_id','item_id']];
 document.querySelectorAll('input[data-gfx]').forEach(i=>{const v=i.value.trim().split(' ')[0];if(v)rows.push([i.dataset.gfx,v]);});
 const blob=new Blob([rows.map(r=>r.join(',')).join('\n')],{type:'text/csv'});
 const a=document.createElement('a');a.href=URL.createObjectURL(blob);
 a.download='gfx_labels.csv';a.click();
}
window.addEventListener('load',load);
"""


def main() -> None:
    db_path, sprite_dir, out_path = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    db = sqlite3.connect(db_path)

    sprites = {p.stem for p in (sprite_dir / "gfx").glob("*.png")}
    icons = {p.stem: f"items/{p.name}" for p in (sprite_dir / "items").glob("*.png")}

    gfx_rows = db.execute(
        """
        SELECT i.gfx_id, COUNT(*) nodes, COUNT(DISTINCT m.sub_area_id) sub_areas,
               g.item_id, r.name_fr
        FROM interactions i
        JOIN map_information m ON m.id = i.map_id
        LEFT JOIN gfx_resource_mapping g USING (gfx_id)
        LEFT JOIN resources r ON r.item_id = g.item_id
        GROUP BY i.gfx_id ORDER BY nodes DESC
        """
    ).fetchall()

    items = db.execute(
        """
        SELECT r.item_id, COALESCE(r.name_fr, r.name_en, '?') name, i.icon_id
        FROM resources r LEFT JOIN item i ON i.id = r.item_id
        ORDER BY name
        """
    ).fetchall()

    icon_of = dict(db.execute("select id, icon_id from item"))
    rows = []
    for gfx, nodes, sub_areas, guess, guess_name in gfx_rows:
        sprite = (
            f'<img src="gfx/{gfx}.png" width="96">'
            if str(gfx) in sprites
            else '<div class="no">no png</div>'
        )
        icon_id = icon_of.get(guess)
        icon = (
            f'<img src="{icons[str(icon_id)]}" width="48">'
            if icon_id and str(icon_id) in icons
            else "<div class='no'>?</div>"
        )
        rows.append(
            f"<tr><td class=mono>{gfx}</td><td>{sprite}</td>"
            f"<td class=mono>{nodes} nodes<br>{sub_areas} sub-areas</td>"
            f"<td>{icon}</td><td class=mono>{f'{guess} {guess_name}' if guess else ''}</td>"
            f"<td><input id=l{gfx} data-gfx={gfx} list=items placeholder='item id or name'></td></tr>"
        )

    grid_rows = []
    for item_id, name, icon in items:
        img = (
            f'<img src="{icons[str(icon)]}" width=48>'
            if icon and str(icon) in icons
            else "<div class=no>?</div>"
        )
        grid_rows.append(f"<tr><td class=mono>{item_id}</td><td>{img}</td><td>{name}</td></tr>")
    grid = "".join(grid_rows)
    options = "".join(f'<option value="{i} {n}">' for i, n, _ in items)

    html = f"""<!doctype html><meta charset=utf-8><title>harvest gfx &rarr; resource</title>
<style>{CSS}</style>
<h1>Harvest graphics ({len(gfx_rows)}) — type the resource id or name next to each sprite</h1>
<p class=mono>{len(sprites)} sprites available locally; "no png" = that texture set is not downloaded
(repair the client in the Ankama launcher to get them). The matcher guess is only a candidate.</p>
<p><button onclick="download()">Download labels.csv</button> <button onclick="save()">keep my labels</button>
<datalist id="items">{options}</datalist>
<table><tr><td>gfx</td><td>sprite</td><td></td><td>guess icon</td><td>guess</td><td>label (item id name)</td></tr>
{"".join(rows)}</table>
<h2>All harvestable resources ({len(items)})</h2>
<table id=grid>{grid}</table>
<script>{JS}</script>
"""
    out_path.write_text(html, encoding="utf-8")
    print(f"{out_path}: {len(gfx_rows)} gfx rows, {len(sprites)} sprites, {len(icons)} icons")


if __name__ == "__main__":
    main()
