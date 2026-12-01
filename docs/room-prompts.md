# ChatGPT room prompts

Each prompt below is complete. Paste one prompt into ChatGPT image generation per room.

After generating, save each image to `assets/rooms/landscape/` (or `portrait/`) with a descriptive name. Then mark the frame with:

```
.venv\Scripts\python tools\mark_room.py assets\rooms\landscape\<file>.png
```

The helper checks the opening is within 3% of the A-paper ratio (1.414). If it's off, regenerate or let the helper crop the opening.

Tips: if ChatGPT puts artwork in the frame, angles the camera, or adds a white mount, reply "regenerate: keep the frame completely empty pale grey, camera dead straight-on, no mount".

---

## Palette 1: alpine valley (`sage-oak-warm`, `alpine`, `green-gold`)

Based on 001-alpine-valley: cerulean sky into warm gold, snow white with lavender-blue shadows, olive and moss green, deep pine green, ochre light, stone grey, small violet and yellow accents. The rooms stay muted so the painting is the hero.

### 1. Living room (hero), black frame

Save as `living-sage-black-01.png`.

```
Photorealistic interior photograph, 3:2 landscape image, of a calm Scandinavian-meets-cottage living room. Warm cream plaster wall with a slight sage-green undertone. Below the frame, a low oak sideboard with a stoneware vase of dried grasses off to one side and a small stack of books. To one side, the edge of a moss-green linen sofa with an ochre/mustard cushion and a dusty cornflower-blue wool throw. Light oak floor, natural jute rug. Muted, earthy, sunlit late-afternoon mood.

Camera faces the wall perfectly straight-on at the frame's height, with no tilt or angle, so the frame is a perfect rectangle. One empty picture frame hangs on the wall in LANDSCAPE orientation. Its outer proportions are about 1.414 wide to 1 tall (A-paper ratio). Thin, simple, flat matte BLACK moulding about 12 mm wide. NO mount or white border. Behind the glass is a completely blank, flat, evenly lit pale grey surface: no artwork, no pattern, no reflections or glare. Nothing overlaps the frame (no plants, lamps or furniture in front of it). The frame fills about 30-40% of the image width and sits above the furniture. Soft natural daylight from the side. No people, no text, no logos.
```

### 2. Bedroom, oak frame

Save as `bedroom-olive-oak-01.png`.

```
Photorealistic interior photograph, 3:2 landscape image, of a serene bedroom. Soft warm-white wall. Below the frame, the top of an upholstered headboard in deep olive green. Bedding in oatmeal linen with a pale lavender-grey throw and one mustard cushion. A small oak bedside table at the edge of the image with a ceramic lamp (not overlapping the frame). Golden-hour light.

Camera faces the wall perfectly straight-on at the frame's height, with no tilt or angle, so the frame is a perfect rectangle. One empty picture frame hangs on the wall in LANDSCAPE orientation. Its outer proportions are about 1.414 wide to 1 tall (A-paper ratio). Thin, simple, flat natural OAK moulding about 12 mm wide. NO mount or white border. Behind the glass is a completely blank, flat, evenly lit pale grey surface: no artwork, no pattern, no reflections or glare. Nothing overlaps the frame. The frame fills about 30-40% of the image width and sits above the bed. Soft natural daylight from the side. No people, no text, no logos.
```

### 3. Hallway, white frame

Save as `hallway-sage-white-01.png`.

```
Photorealistic interior photograph, 3:2 landscape image, of a bright entrance hallway. Upper wall painted pale stone grey, lower half wood panelling in muted sage green. Below the frame, a narrow oak console with a small brass dish and a sprig of eucalyptus in a glass jar. Pale stone floor. Morning light.

Camera faces the wall perfectly straight-on at the frame's height, with no tilt or angle, so the frame is a perfect rectangle. One empty picture frame hangs on the wall in LANDSCAPE orientation. Its outer proportions are about 1.414 wide to 1 tall (A-paper ratio). Thin, simple, flat matte WHITE moulding about 12 mm wide. NO mount or white border. Behind the glass is a completely blank, flat, evenly lit pale grey surface: no artwork, no pattern, no reflections or glare. Nothing overlaps the frame. The frame fills about 30-40% of the image width and sits above the console. Soft natural daylight from the side. No people, no text, no logos.
```

### 4. Portrait version (for later portrait designs)

Use any of the room descriptions above, but replace the frame paragraph with this one. Save the result in `assets/rooms/portrait/`.

```
Photorealistic interior photograph, 2:3 PORTRAIT image. Camera faces the wall perfectly straight-on at the frame's height, with no tilt or angle, so the frame is a perfect rectangle. One empty picture frame hangs on the wall in PORTRAIT orientation. Its outer proportions are about 1 wide to 1.414 tall (A-paper ratio). Thin, simple, flat moulding about 12 mm wide. NO mount or white border. Behind the glass is a completely blank, flat, evenly lit pale grey surface: no artwork, no pattern, no reflections or glare. Nothing overlaps the frame. The frame fills about 35-45% of the image width. Soft natural daylight from the side. No people, no text, no logos.
```
