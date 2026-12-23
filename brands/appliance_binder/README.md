# Brand assets

Artwork for the Home Assistant brands repository
(`custom_integrations/appliance_binder/`). That repository wants PNG files on
a transparent background: `icon.png` 256x256, `icon@2x.png` 512x512 and
`logo.png` (wordmark, height 256). Submit them there once the design is
settled; the device page shows "logo not available" until then.

`icon.svg` is the source design. `render.py` draws the same geometry with
Pillow and writes the three PNGs (nothing on the dev Mac rasterises SVG with
transparency):

    uv run python brands/appliance_binder/render.py
