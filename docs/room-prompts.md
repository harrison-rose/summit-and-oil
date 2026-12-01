# Room prompts: empty walls

Rooms are photos of an **empty wall above furniture, with no picture frame**. The pipeline draws the frame itself (black, white or oak pine, 12 mm moulding, exact A-paper ratio), so any room works with any painting and any frame colour.

**How to use (by hand, until the local generator in build step 9):**
- Use Google Gemini (free) or any image tool you have.
- Copy only the text inside a grey code box. Headings and notes are for you; don't paste them.
- **Don't attach a painting.** The pipeline puts your painting in by code, so customers see its real pixels.
- Start a **new chat for each room**, so one room's style doesn't carry into the next.
- Download the image at full size, not a screenshot or preview.
- Save it in `assets\rooms\` with the name given, then mark where the frame hangs:

```
.venv\Scripts\python tools\mark_room.py assets\rooms\<file>.png
```

**If it goes wrong:** if the tool adds a picture, frame, mirror or TV to the wall, reply: "Regenerate: the wall above the furniture must be completely empty and plain, nothing hanging on it, camera dead straight-on."

---

## Mood: sage-oak-warm (`sage-oak-warm`, `alpine`, `green-gold`)

Suits the alpine valley: cerulean sky into warm gold, snow white with lavender-blue shadows, olive and moss green, deep pine green, ochre light, stone grey. The rooms stay muted so the painting is the hero.

### 1. Living room (hero)

Save as `living-sage-01.png`.

```
Photorealistic interior photograph, 4:3 landscape image, of a calm Scandinavian-meets-cottage living room. Warm cream plaster wall with a slight sage-green undertone. A low oak sideboard against the wall with a stoneware vase of dried grasses at one end and a small stack of books at the other. To one side, the edge of a moss-green linen sofa with an ochre/mustard cushion and a dusty cornflower-blue wool throw. Light oak floor, natural jute rug. Muted, earthy, sunlit late-afternoon mood.

The camera faces the wall perfectly straight-on at about chest height, with no tilt or angle, like an architectural elevation photo. The wall above the sideboard is completely EMPTY and plain: no pictures, frames, mirrors, shelves, TV, lamps or plants on or in front of it. That empty wall area fills about the middle half of the image width, with space above it. Soft natural daylight from the side. No people, no text, no logos.
```

### 2. Bedroom

Save as `bedroom-olive-01.png`.

```
Photorealistic interior photograph, 4:3 landscape image, of a serene bedroom. Soft warm-white wall. The top of an upholstered headboard in deep olive green against the wall. Bedding in oatmeal linen with a pale lavender-grey throw and one mustard cushion. A small oak bedside table at the edge of the image with a ceramic lamp. Golden-hour light.

The camera faces the wall perfectly straight-on at about chest height, with no tilt or angle, like an architectural elevation photo. The wall above the headboard is completely EMPTY and plain: no pictures, frames, mirrors, shelves, lamps or plants on or in front of it. That empty wall area fills about the middle half of the image width, with space above it. Soft natural daylight from the side. No people, no text, no logos.
```

### 3. Hallway

Save as `hallway-sage-01.png`.

```
Photorealistic interior photograph, 4:3 landscape image, of a bright entrance hallway. Upper wall painted pale stone grey, lower half wood panelling in muted sage green. A narrow oak console against the wall with a small brass dish and a sprig of eucalyptus in a glass jar. Pale stone floor. Morning light.

The camera faces the wall perfectly straight-on at about chest height, with no tilt or angle, like an architectural elevation photo. The plain grey upper wall above the console is completely EMPTY: no pictures, frames, mirrors, hooks, shelves or plants on or in front of it. That empty wall area fills about the middle half of the image width, with space above it. Soft natural daylight from the side. No people, no text, no logos.
```

## Portrait paintings

No separate rooms are needed. When marking a room, press `o` in `mark_room.py` to add a portrait placement as well; it needs a taller empty wall area, which the prompts above leave room for.
