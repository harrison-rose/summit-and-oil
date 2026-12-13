---
description: Fetch Unsplash mountain photos, curate them against my paintings, keep the best in photos\
argument-hint: <query> <count> [theme id]
---

Fetch and curate inspiration photos for Summit & Oil. Arguments: $ARGUMENTS

1. Split the arguments into a search query, a count and an optional theme: if the last word is a theme
   id from C:\Dev\summit-and-oil\sources\themes.toml (alps, swiss-alps, french-alps, italian-alps, albanian-alps, austrian-alps, lake-district, highlands, dolomites, eryri),
   it's the theme; then the last number is the count (default 10); the rest is the query.
   Run from C:\Dev\summit-and-oil\inspo-fetcher:
   `.venv\Scripts\python get_inspo.py "<query>" --count <count>` (add `--theme <id>` if given)
   Show me the summary. If nothing was saved to staging, stop here and say why.

2. Run `.venv\Scripts\python get_inspo.py --previews`. Look at `_previews\references.jpg` (my paintings)
   and then at every staged preview it lists, one by one.

3. Score each staged photo 1-10 on:
   1. Clear focal point: a standout peak, ridge, lake or cabin the eye goes to first.
   2. Light and colour: golden hour, alpenglow, dramatic sky, rich but natural colour.
   3. Composition and depth: foreground interest leading to the peaks, balanced, not cluttered.
   4. Print appeal: would it work as wall art in a living room, and translate into thick, textured
      oil brushstrokes?
   5. Fit with my range, while adding something new rather than repeating a print or photo I have.
   Only 7+ means "a buyer would see the print and want it on their wall". Be strict: renders, heavy
   filters, dark or grainy shots, people as the subject, and near-repeats of my prints score low.

4. Write the scores to `staging\<date>\scores.json` as a list of
   `{"file": "<staged file name>", "score": <1-10>, "note": "<one-line reason>", "closest": "<NNN-name of my closest print>"}`
   then run `.venv\Scripts\python get_inspo.py --curate staging\<date>\scores.json`.

5. Give me the shortlist the command prints: the kept photos ranked, each with its score, why it
   works, the closest existing print, and "Photo by <name> on Unsplash". Then one line on the rejects.

Never delete inspo.db. Never touch files in photos\ other than through get_inspo.py.
