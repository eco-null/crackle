# Crackle design

Warm and quiet: cream paper and warm ink (or the same roles inverted for dark rooms), frosted-glass controls over a softly blurred room. The 3D turntable is the only rich object on screen. User decision 2026-11-27: cream/warm palette and glass replace the default zinc for this project.

## Scene
- Layout follows a two-column player: info, transport, search and lyrics on the left; the deck fills the right ~two thirds (`#deck-zone`), framed by `placeCamera()` in `js/deck3d.js`.
- The deck is built at real scale in cm (45×35 cm plinth, 30.5 cm record, 10 cm label, 23 cm tonearm). Keep new parts in those units.
- Reflections: the arm, its bearing and the controls each mirror a small stand-in of the deck (plinth, platter, record, label) under the room's picture (`renderProbes()`); chrome without it reads as tinted plastic. Room tint is halved in reflections, so silver stays silver. The plinth's clear coat and the record mirror what stands on them (`Mirror`, high and balanced tiers).
- Nothing the deck reflects may jump. Two rules:
  - The mirrors and the screen-space occlusion are kept pictures, taken again only when they no longer fit (`Taken`, `outdated()`). In between they are laid on their plane of the deck as the camera sees it now; left where they were on screen they would stand still and then jump, several times a second. What decides is by how many pixels they are off, including the arm's sway once a turn. One is taken a frame, more only when things move fast: all of them in one frame made that frame late. A mirror's picture is laid as deep below its surface as the things it shows stand above it (`deep`): laid on the surface it lags behind the camera.
  - A new room or body comes up in the reflections (`Reflected`, 1.4 s with the photo, .5 s after a change of body or record). Never assign another picture to `scene.environment` or a metal's `envMap`: every shine on the deck would change within one frame.
- Close up (zoom past 1.25x, high tier) the picture has a shallow depth of field focused on the stylus; the default view stays sharp throughout.
- Round metal parts are turned: `turned()` takes an outline of [radius, height, rounding] and lays it out in centimetres, so every edge is rounded and brushing and knurling have one scale and run the way the tool did. No bare `CylinderGeometry` for visible hardware: its razor edges and stretched textures are what looks like CG. Flat faces are crowned (`crown()`), so highlights roll across them.
- Surfaces: brushed metal, polished chrome, knurling with dark valleys (`knurlMaps()`), black powder coat (`powderNormal()`), rubber. Slots are holes (`holeMat`), not grey paint.
- Shadows open up with the distance they fall (`SoftShadows`, `softShadow()`): sharp where a thing stands, wide further out, by the size of the lamp (`KEY_SIZE`, `SUN_SIZE`, `LAMP_SIZE`). three only draws the plain depth maps; averaging them and reading them is ours. A shadow with one width all along looks cut out with scissors.
- Reflections that run downward are followed to what lies there (`below()`): the record, the deck's top or the table, as bright as it is at that spot, sun patches and shadows included. That is what puts metal on the deck instead of in front of it. The table also lights the deck's sides from below.
- In a bright photo most of the wall is as light as a lamp in a dark one: only what stands out in its own room shines in reflections (`shines` in `analyseRoom()`). Boosting all of it turns vinyl and lacquer white.
- Nothing black is darker than about 1 % (`#1c1c1e`): below that a part reads as a hole.
- A cookie's leaves are drawn at their real size in centimetres (`goboTexture()`), sharp first and blurred once per layer; blurring each leaf takes twenty seconds.
- Shader length is start-up time: every material carries these pieces, so look a thing up once and blend what goes into it.
- Light: one key light leads and casts the shadows; everything else only fills. The softbox and the glow from behind are painted into the picture the deck reflects, never added as lights of their own: a light without a shadow washes out contacts and turns silver into white paint. `FILL` and `FILL_BOX` hold the balance. The picture is a photo-studio HDRI (Poly Haven `brown_photostudio_02`, CC0) or the room's photo; `drawnStudio()` stands in until it loads.
- Shade, four layers, each for what the others cannot see:
  - `SkyShade`: how much of the sky each point of the deck's top and of the record sees past the parts on it, worked out from a height map from above. All tiers, no grain, independent of the view, redrawn only when a part moves. Only light from around is held back by it.
  - `armShade()` / `armMirror()`: the arm's bearing as a handful of simple shapes in the shader, for the gaps between stacked parts and for what a metal part still mirrors past its neighbours. Compiled only into materials marked `among()`. When a part of the bearing changes size, change its shape in `armParts()` too, a hair smaller than the real one. The arm's own shapes follow its lift (`uArm.z`).
  - `TableShade`: what each point of the table still gets of the room's light past the deck, from 1024 rays into the very picture the deck reflects and as many over the width of the main light. The shade lies where that room is dark: toward the camera with a window behind, round the foot under a skylight, on the far side of a lamp. Worked out when the room or the body changes, a slice a frame; one texture read after that. On top of it `footing()` darkens the last centimetres before the deck's foot in every room, on the lit side too: without that line the deck hovers.
  - Ground-truth AO on screen (GTAOPass, high and balanced) for the small rest, tinted by the surface so corners in oak are brown and not grey.
- Where a room's light stands is read off its photo, never guessed: `keyAt` and `sunAt` in `ROOMS` (x right, y up, z toward the camera). Look at which way the sun patches and shadows on the photo's wall lean. A window behind the deck leaves the front in shade; `fill` lifts it, `sky` is the colour of the shade as the photo has it: measured, most of these rooms are neutral to warm, not blue, and up close the light moves overhead (`keyNear`), or it would mirror into the camera and turn vinyl silver.
- `wide` is the light's size: a window wall .5, a lamp .15. A lamp also falls off across the deck and the table (`near`, `uKeyFrom`), which is what keeps a plain front from looking painted.
- The side of the room behind the camera is a quiet, paler mix of the photo's light (`room` in `skyPicture()`), not the photo mirrored: that would put a second window there.
- In daylight the stylus lamp, its beam and the strobe are held back (`daylight`).
- The plinth is laid out in centimetres and its veneer folds over the edges (`veneerUV()`): one grain scale on every side.
- The tone curve is Khronos Neutral with less than half of its black subtraction. In full it takes 4 % off everything, which a dim room does not have to give: walnut turned black-red and black metal a hole, beside a photo that kept both.
- The window light stays in the scene in every room, at zero where there is no sun: another number of lights is another set of all shaders. Anything that reads its shadow map must ask first whether it shines (`uSunny`).
- Walnut and oak use scanned PBR sets (colour, normal, roughness) from Poly Haven under a clear coat; the Codex photo textures are the other woods, the fallback and the swatches. Rosewood keeps to its photo: the scan at Poly Haven is a bubinga-like figure without the black streaks.
- A body's picture is brought to the average colour `tone` in `MATERIALS`. Doing that per channel blows up its small differences in hue into olive and orange streaks, so each point keeps its lightness and only a part (`hues`) of its own hue.
- Grain runs left to right on the top and level round the front and the sides, as one leaf. Folded down over the sides it stood upright there and looked like a row of boards.
- Under a clear coat the base hardly mirrors (`specularIntensity`), and the plinth's sides, seen almost edge on, hold their mirror back (`held` in `bodyMat`): otherwise dark wood gets a grey veil and a pale grey end.
- Metals halve the tint of what they mirror below them, like the room's: a silver post on walnut would turn to copper. Black hardware is an anodised skin (metalness .84), not bare metal, so it never becomes a hole.
- Camera sits slightly right of the deck so the deck turns toward the panel on the left.
- Quality tiers and the frame-rate governor are described at `TIERS` and `govern()` in `js/deck3d.js`.
- Close up the vinyl shows its grooves one by one and wood its pores; both fade out before they are finer than a pixel. Marbled and splatter pressings follow the press: the colours run outward from the label (`marbleMap()`, in a worker).
- Record surface is generated: a radial profile (track gaps, rolled edge, groove strength) and a small map of loud and quiet passages with a little dust. Highlights stretch across the grooves, which gives the radial wedges; keep three's anisotropy direction pointing outward. The dead wax carries the run-out groove and a hand-scratched matrix number. The label is a separate disc, and the vinyl ring stops at its edge (no shared plane, no z-fighting).
- Glass controls: translucent warm fill, a top sheen, a 1px light edge, backdrop blur. One primary control (play) in solid ink.

## In the room
- Zooming out past the full deck steps back (`setAway`): a level camera, as interiors are photographed, at the height and distance that put the deck's foot, its width and the horizon where `seat` in `ROOMS` says the photo has them. `placeSeat()` places photo and seat with the same numbers, so they agree at every window size.
- The way there is one number, `away`, on a minimum-jerk curve that starts from wherever it is and however fast it moves. Camera, photo, focus, table and light all read it; nothing on the way has a clock of its own, and nothing is drawn or loaded for the first time on it. The soft and the sharp photo lie exactly on each other, so one coming up over the other is a pull of focus, and it comes late: a sharp wall behind a deck seen from above stands on its head. A table of ours spreads out from under the deck (`uReach`) and shows its far edge only once the camera is level.
- Zooming in the room (`setRoomZoom`, to 3x) is the lens alone: photo and camera grow about one point of the page, from the same standpoint, so they agree at every step. Moving the camera in would need a photo with depth.
- The words' veil lies behind the deck up close and in front of deck and table in the room, where it ends before the deck begins; one behind the canvas would fade the wall and leave our table bright.
- A photo with a table lends its own: the deck adds only its shadow, its image in the polish and the grain that brings the blurred top back into focus round it (`layMat`). Elsewhere a table of our own stands in front (`TABLES`, `tableMat`). To add a room, read `at`, `horizon` and, without a table, `edge` off the photo.
- Nothing slides: pointer parallax and camera drift stop, and the whole picture moves a pixel at a time instead (`sway`), for OLED panels.
- With the controls on the right the photo, its light and the deck's turn are mirrored, because every photo keeps its furniture on the left and the wall free for the deck.

## The fireside room
- It is an extra, beside the photo rooms and in place of none of them: Fireplace, the photo, stays as it is. It has a wide card of its own above the photos in the sheet, marked 3D, and comes last when R goes through the rooms.
- `live` in `ROOMS` names a room that is modelled (`js/hearth`), not photographed. Its photo (`img`, taken by the app itself from the seat, without the deck and with the camera's idle sway held at nought) stands in until it has arrived, and stays where it cannot come (data saver, an error). Everything a photo room can do must still work with that picture.
- The fire is what the room is for: nothing tall may stand between the seat's eye and the grate (`library()` in `tools/hearth/room.py`), and it never rests; only reduced motion stills it.
- `Turntable.buildBackdrop()` lays the finished room under the deck with its depth. The room has its own exposure and white balance there, so the deck's tone curve stays one for all rooms. The deck lights itself from a picture of the room taken where it stands (`HearthRoom.around()`).
- The deck's shade on the console is baked in (`shaded` on the seat); the table adds only its gloss. Move the deck and it must be baked anew.
- Light is stored twice, lamps and fire, and the fire's in three shares (left, middle, right of the grate). `Fire.light` says how strong each burns; that is all the page needs to make the shadows sway. Never add a point light for it.
- Large things keep their light in lightmaps, small ones in the corners of their triangles. A small thing that looks flat or blotchy needs more corners (`fine()`), not a lightmap.
- The picture to match is a path-traced one from the same seat, with the same light and the same film. Levels are set there (`tools/hearth/view.py`), never by eye in the shader: if the page looks darker than the path tracer, something is lost on the way, not too weak at its source.
- Relief is lit by where the light comes from: a second set of maps (`from-*`, `glare-*`) keeps its direction for every spot. A stone wall under one soft average light is a photo of a stone wall glued on.
- Where things touch there is shade (`lens.js`, GTAO), on top of what the lightmaps know: they are too coarse for the last centimetre. The console's top is a real mirror, dulled by the wood's own roughness and by how far a thing stands over it.
- In the hearth the light is a thousand times what it is across the room. `HOLD` in `room.js` keeps it back there, stuff by stuff, as a second exposure would. The bricks behind the flames must stay dark: a flame before a bright wall is pale, whatever its colour. It is measured from the fire at rest, or the flicker would hold itself back.
- The flames are a film of a gas fire worked out around these very logs (`flames.py` says how to make it again). Move a log and the film must be shot anew.
- Baked light is cleaned by `settle.py`: sparks are shared out among what lies near and faces the same way, never clipped, or the small lamps go out. If blots show on a wall, look there first, and only then add samples.
- What nobody can see gets no light and no triangles (`unseen()` in `bake.py`), except in the joints between stones, which `pack.py` puts back, black: through a joint left empty the evening shines.
- `film.js` holds the exposure and the curve for the room, and its inverse for flames, which are drawn as they should look. Colour is chosen before the light is traced (`colours.py`): woods reflect 5 to 25 %, no wood is as orange as a scan of it.
- Edges are smoothed over time (`Post.gather`), so everything in the room moves by less than a pixel from frame to frame; whatever must not smear (flames, snow) is drawn after the solid things and is soft by itself.
- The lens is a thin one: sharp at the deck, softer with distance, and sharp at the fire when one looks about the room.
- To change it: edit `tools/hearth/room.py`, then `room.py`, `bake.py prep | light | clean`, `pack.py` (each says how in its first lines). `pack.py` writes the new version into `room.js`, which is what makes browsers fetch it.

## Details
- Hardware finish (tonearm, headshell, platter rim, knobs, buttons) is chosen apart from the body (`prefs.metal`).
- No part runs into another: where two meet there is a joint, as on the real thing. The headshell narrows into a round neck with a flange, then a rubber washer, then the arm's knurled nut.
- Headshell is an extruded, bevelled plate with mounting slots, screws and an engraved name; the cartridge has coloured leads, a cantilever and diamond; the counterweight carries a printed scale; a cue platform rises under the tube.
- Buttons are brushed aluminium with engraved labels; LEDs are domed lenses that spill a little light on the panel; body silkscreen (SPEED, POWER, PITCH) switches ink for light and dark bodies.
- Clear-coated bodies carry faint swirl marks in the clear coat; shadows are variance maps with a mip chain.
- Dust cover: one rounded smoked-acrylic hood with a 5 mm wall and hinges, rendered inside then outside for correct layering.

## Motion
- Strobe: under its orange lamp the lower row of dots stands still at the exact speed and creeps with the pitch; everywhere else the running dots blur.
- Pressings sit a fifth of a millimetre warped and a hair off centre; the stylus rides it. The slot this opens between record and platter has its own shade (`slot()`): no map is fine enough for it, and lit it glows.
- Platter: torque-limited spin-up (~0.9 s) and electronic brake (~1.6 s), acceleration itself ramps so there is no jolt. 33⅓, 45 or 78 rpm, ±8% pitch.
- Tonearm: cue up, travel on a minimum-jerk curve (0.7–3.2 s), settle 0.25 s, then a slow hydraulic descent. It never moves sideways while lowered except for groove tracking; any jump over 0.15° lifts first. While playing it sways very slightly once per turn, like a real pressing.
- Opening shot: a 2.4 s dolly in. Focus mode moves the framing on a 0.9 s ease; opening the lyrics there never moves it. Knob, fader and lid run on critically damped springs; LEDs and the lamp fade in.
- Album change: arm returns to rest, platter stops, record lifts 9 cm and the new one drops, then the platter starts and the arm cues in.
- Dragging the arm lifts it and follows the pointer; dropping it on the record seeks.
- UI motion 150–200 ms, `cubic-bezier(0.16, 1, 0.3, 1)`; all of it honors `prefers-reduced-motion`.

## Chrome
- Dock and brand hide after 3.5 s idle; focus mode hides the info column and centers the deck, with one lyric line under it.
- Primary button is inverted neutral. Status color only on the source dot and badges.
- Type: Inter for reading, JetBrains Mono for times, labels and engravings.
