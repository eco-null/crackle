<div align="center">

<img src="assets/mark.svg" width="56" height="56" alt="">

# Crackle

A photoreal turntable for the big screen. Put it on a TV, play something slow, let the record turn.

[**Open Crackle**](https://eco-null.github.io/crackle/) · Spotify · YouTube · your own files · synced lyrics

<img src="docs/hero.webp" alt="Crackle playing a record on a dark walnut turntable in a warm listening room" width="100%">

</div>

## Why

I wanted the feeling of a record player in the room while music plays from a streaming app, on the TV, without a busy music UI in the way. So I built one: a real-time 3D turntable at real scale that follows whatever is playing. It is free, open source and runs in the browser. Nothing to install.

## What it does

**A turntable that behaves like one**

- The platter spins up under torque and coasts down. The tonearm lifts on its cue, travels on a smooth curve, sets down on the lead-in and tracks inward with the song. It cues up when you pause and returns to its rest when you stop.
- Drag the arm anywhere on the record to seek, or click the progress bar.
- If you want it, the record makes its own sound: a needle drop, a little rumble, and crackle that comes round again with every turn. Off by default, in **Turntable → Sound**.
- When the album changes, the arm parks, the platter stops, and the record lifts off and is replaced. The cover art is printed on the label and turns with the record.
- A pop-up stylus lamp rakes a warm V of light across the grooves toward the needle, with a little dust drifting in the beam.
- 33⅓, 45 and 78 rpm, pitch fader, dust cover. At the right speed the strobe's orange light holds a row of dots on the platter still; move the pitch and they start to creep.

**Lit by the room it is in**

Each room photo also lights the deck. The photo becomes the reflection environment, and the light rig reads where the photo's window, lamp or fire is, plus its colour and brightness. In a sunny room the chrome catches the window; by the fireplace the wood glows amber and the light flickers. Some rooms add what a photo cannot say: low sun through wooden blinds lays stripes across the deck in the seventies room, olive leaves throw small shadows on the coast, and the neon room lights it pink from one side and blue from the other.

<img src="docs/customize.webp" alt="The turntable settings open on the left while the deck turns toward the viewer in a japandi room" width="100%">

**Bodies, layouts, pressings, rooms**

- 10 bodies: dark walnut, wenge, smoked oak, rosewood, natural oak, cream lacquer, forest lacquer, satin black, brushed aluminium, Nero marble.
- 3 control layouts: classic (speed buttons in a front row), studio (speeds and a long pitch fader under the right hand, a big volume dial behind the platter) and minimal (a round start button, a rotary speed selector and one large dial).
- 4 hardware finishes, set separately from the body: silver, black, brass, gunmetal.
- 9 pressings: black, smoke, oxblood, amber, cream, marble, splatter, cover-coloured, picture disc.
- 18 rooms: plain, morning, japandi, sunroom, coast, snow cabin, loft, concrete, seventies, desert, rain, reading nook, library, listening room, late bar, fireplace, city night, neon. And one in 3D, fireside, with a card of its own.

Settings open beside the deck, not over it, so you see every change as you make it. The controls can stand on the left or the right; the room turns round with them.

**In the room**

Scroll out, or press O, and the camera steps back until the turntable stands in its room: on the bar's counter, on the window sill beside the cup, on the desk in the library. Where a photo has a table, the deck stands on that one, at the photo's own eye level, with its shadow and its reflection in the polish; where it has none, a table that suits the room is put there. Scroll in to look closer, the room stays round it; press O or double-click to step up to the deck again.

<img src="docs/room.webp" alt="The turntable on a window sill beside a cup of tea, rain running down the glass behind it" width="100%">

The shade under and around the deck is worked out from the room itself. With a window behind it the shadow falls toward you, beside a lamp it falls away from the lamp, and under a skylight it gathers round the feet.

<img src="docs/rooms.webp" alt="Four rooms: natural oak on the coast, rosewood in the seventies room, smoked oak in the concrete room, cream lacquer above the city at night" width="100%">

**A room you can look around in**

Fireside is not a photo. It is a whole room at real size: a stone chimney with a log fire, a leather sofa, bookcases, a record collection, snow outside the window. The turntable stands on a console in the middle of it.

<img src="docs/fireside.webp" alt="The turntable on its console in the fireside room, a log fire burning in a stone chimney behind it" width="100%">

Step back (O), then drag to look around and scroll out to see all of it. The flames are a gas fire solved in three dimensions around those very logs: they cling to the wood, tear loose and go out. The coals breathe, and the light was traced from three places in the grate, so every shadow in the room moves with the fire, and the room brightens and dims with the flames you see.

The camera focuses by itself on whatever you turn to or zoom in on: the clock on the mantel, the spines on a shelf, the chessmen in the corner. Tap something to focus on it.

<img src="docs/fire.webp" alt="The log fire up close: flames between charred logs, glowing coals under the iron grate, sooty brick behind" width="100%">

**Focus mode**

Only the record. Scroll to move in close to the needle. One button brings the lyrics back on the left, and nothing else; the deck stays where it is.

<img src="docs/focus.webp" alt="Focus mode, zoomed in on a spinning record and the tonearm" width="100%">

<img src="docs/lyrics.webp" alt="Focus mode with synced lyrics on the left" width="100%">

## Sources

| Source | What it plays | Needs |
| --- | --- | --- |
| Spotify | Full songs in the browser with Premium. Without Premium it follows whatever your Spotify app is playing. | A Spotify account |
| YouTube | Search results, video or playlist links. Live streams spin forever. | Nothing |
| Previews | 30-second previews of any song, shown when Spotify is not connected | Nothing |
| Files | Audio files you pick or drop on the page | Nothing |

Search covers Spotify (when connected) and YouTube in one box. Synced lyrics come from [LRCLIB](https://lrclib.net).

With Spotify it works like the app:
- **Your library in the search box.** Click into it with nothing typed and your playlists, saved albums and Liked Songs are there; typing finds them first, then songs, artists, albums and playlists.
- **Links.** Paste any Spotify link (song, album, playlist, artist) or a YouTube link and it plays.
- **A queue.** Right-click a result, press its **+** or Shift+Enter to add it; the queue button in the dock (or Q) shows what plays next. Next skips to the queue first.
- **It keeps playing.** When a song, an album or a playlist runs out, a radio around the artist carries on: suggestions from [Deezer](https://developers.deezer.com/api)'s artist radio, played from Spotify. (Spotify's own recommendations are closed to apps like this one, and its autoplay does not run in the browser player.)

Accounts connected before the library arrived need to connect once more to show their playlists.

YouTube videos play in a small card you can drag anywhere. Two optional settings in **Sources → YouTube**, both off by default:
- **In place of the cover:** the video takes the cover's spot in the panel.
- **Ghost video:** at full zoom in focus mode, the clip floats see-through over the record. This places the page in front of YouTube's player, which YouTube's embed policies don't allow, so it stays opt-in.

<img src="docs/phone.webp" alt="Crackle on a phone" width="260" align="right">

## Made for a TV

- Controls and cursor hide after a few seconds. On a remote, the first arrow press brings them back.
- The screen stays awake while music plays.
- The camera drifts very slowly, so no pixel holds the same image for long (kind to OLED panels).
- When the record is stopped almost nothing is drawn but the dust in the lamp's beam, and shadows redraw only when something moves.
- It is built to stay on: a dropped connection does not sign you out of Spotify, and the picture comes back by itself if the graphics driver restarts.
- Works from phone to ultrawide.

<br clear="right">

## Keys

| Key | Action | Key | Action |
| --- | --- | --- | --- |
| Space | Play / pause | F | Focus mode |
| ← → | Previous / next | L | Lyrics |
| / | Search | Wheel, 0 | Zoom, back to the full deck |
| Wheel out, O | Step back into the room | Shift+← → | Controls on the left / right |
| M, Shift+M | Next / previous body | C | Dust cover |
| V | Next pressing | 3 4 7 | 33⅓ / 45 / 78 rpm |
| R | Next room | Enter | Full screen |
| S | Sources | Esc | Close a panel |
| Q | Queue | Shift+Enter | Add the selected result to the queue |

Media keys, headphone buttons and the lock screen work too.

## Install it as an app

Crackle is a web app you can install: in Chrome or Edge press the install button in the dock (or the icon in the address bar), on Android use **Add to Home screen**, on iPhone and iPad **Share → Add to Home Screen**. It opens in its own window without browser chrome, and it opens even without a connection (music still needs one).

## Run it yourself

No build step, no dependencies.

```bash
git clone https://github.com/eco-null/crackle.git
cd crackle
npm start            # serves on http://127.0.0.1:5173
```

Any static file server works too. It is plain HTML, CSS and ES modules. `npm test` checks the Spotify session, link and lyrics handling.

### Spotify

Spotify login uses PKCE in the browser, so there is no server and no secret.

1. Create an app at the [Spotify developer dashboard](https://developer.spotify.com/dashboard).
2. Add your redirect URI exactly: `http://127.0.0.1:5173/` locally (Spotify rejects `localhost`), or your hosted address such as `https://you.github.io/crackle/`.
3. Tick **Web API** and **Web Playback SDK**.
4. Put the client ID in `js/config.js`, or paste it in **Sources → Spotify**.

Apps in Spotify's development mode only accept accounts added under **User Management**. If you host your own copy, use your own client ID.

Playing inside the browser needs Premium and a browser with DRM (Chrome, Edge, Firefox, Safari). Elsewhere, songs start in your Spotify app and the turntable follows.

### YouTube search

Search uses public [Piped](https://github.com/TeamPiped/Piped) mirrors, which are sometimes down. For a reliable route, add a YouTube Data API v3 key (restricted to your site's address) as `YOUTUBE_API_KEY` in `js/config.js`.

## How it's built

- **three.js 0.170** from jsDelivr, no bundler. Physically based materials: turned and brushed metal with anisotropic highlights, real knurling, powder coat, clear-coated lacquer, record grooves computed in the shader. The hardware reflects the deck it stands on, and the lacquer and the vinyl reflect the hardware (planar reflections, redrawn only when they no longer fit and moved along with the camera in between). Change the room and its light comes up in every reflection while the photo fades in. Close up the lens has a shallow depth of field, focused on the stylus.
- **Light that lands:** one key light, with the room's sun where there is one. Shadows start sharp where a part stands and open up with the distance they fall (variance soft shadow maps). In its room, metal and lacquer mirror the table and the deck's top as they are lit at that spot, leaf shadows included. The rest comes from the room's picture and is held back wherever a part covers the sky, from a shade map of the deck, analytic shading between the tonearm's parts and ground-truth ambient occlusion on screen. What reaches the table is traced: a thousand rays from every point of it into the room's picture, once per room. Tone mapping happens before the multisampled edges are averaged.
- **A room in real time:** 7 by 6.6 metres, modelled in Blender and lit once by path tracing: one set of lightmaps for the lamps and the dusk, one for the fire, and a map of how the fire's light shifts as it moves. The page adds what follows the eye: relief, reflections from two blurred cube maps, the fire itself mirrored in floor and brass, depth of field, bloom. Room and deck share one depth buffer, so a lamp can stand in front of the plinth and the plinth in front of the fire.
- **Real scale in centimetres:** 12" record, 23 cm tonearm with 22° offset, lead-in at 14.75 cm, run-out at 6.4 cm.
- **Motion:** quintic minimum-jerk arm travel, hydraulic cue descent, torque-limited platter, critically damped springs for knobs, faders and lid.
- **Adaptive quality:** three tiers picked from the device; if frames run late the resolution drops, then the tier, and both come back when there is room. Shaders compile in the background before the first frame, so the page never freezes.

```
index.html        page and controls
css/app.css       layout, glass, themes
js/deck3d.js      the 3D turntable: model, materials, lighting, motion
js/app.js         state, search, panels, keys
js/materials.js   bodies, pressings, hardware, rooms
js/hearth/        the fireside room: room.js draws it, fire.js burns, air.js is what hangs in the air, lens.js and film.js are the camera
tools/hearth/     how that room was modelled, lit and packed (Blender, Python); not needed to run
js/sources/       spotify.js, youtube.js, local.js
js/lyrics.js      LRCLIB lookup
js/surface.js     needle drop and surface noise
```

## Credits

- Room photos and the wenge, smoked oak, rosewood and marble textures were generated for this project with Codex.
- Wood scans and the studio HDRI: [Poly Haven](https://polyhaven.com) (CC0), loaded from its CDN.
- Fireside room: furniture and lamps from [Amazon Berkeley Objects](https://amazon-berkeley-objects.s3.amazonaws.com/index.html) (CC BY 4.0, © Amazon.com; Collins et al., CVPR 2022; meshes thinned, textures scaled, lampshades cut free), plants, ornaments, stone, wood and plaster from [Poly Haven](https://polyhaven.com) (CC0). The fire, logs, books, sleeves, hi-fi and textiles were made for it. Its light was baked with Blender's Cycles and cleaned with Intel Open Image Denoise.
- Record grooves, label paper, strobe dots and knurling are generated in code.
- Lyrics: [LRCLIB](https://lrclib.net). Previews: iTunes Search API.

## License

[MIT](LICENSE) © eco-null
