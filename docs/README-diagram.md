# Re-rendering the architecture diagram

`architecture.svg` is the source. To regenerate the PNG after editing it:

```bash
python3 - <<'PY'
from playwright.sync_api import sync_playwright
import pathlib
svg = pathlib.Path('docs/architecture.svg').read_text()
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 1480, "height": 1120}, device_scale_factor=2)
    pg.set_content(f'<body style="margin:0;background:#0a0d12">{svg}</body>')
    pg.wait_for_timeout(400)
    pg.locator("svg").screenshot(path="docs/architecture.png")
    b.close()
PY
```

Any SVG renderer works; the script above is just what produced the committed
PNG. The diagram uses no external fonts, so it renders the same anywhere.
