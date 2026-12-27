// Looks for the 3D deck: plinth bodies, record pressings, metal finishes and rooms.

// Absolute URL so it also works when passed through CSS custom properties.
export const asset = (name, ext = 'webp') => new URL(`../assets/${name}.${ext}`, import.meta.url).href;

// body: wood/stone textures use `tex`; lacquers are a plain `color`. tone: the average colour the picture is brought to; hues: how much of
// its own differences in hue it keeps (.4 unless said). turn: the scan's grain runs up the picture and is laid along the deck, with
// this offset.
// metal: finish of platter rim, tonearm, knobs and buttons. mat: what the record sits on.
export const MATERIALS = [
  { id: 'walnut', name: 'Dark walnut', note: 'oiled · warm', body: { tex: 'walnut', tone: '#573a28', pbr: 'dark_wood', repeat: .55, roughness: 1, normal: .8, clearcoat: .6, clearcoatRoughness: .22, bump: 1.4 }, metal: 'silver', mat: 'rubber', led: '#ffb45c' },
  { id: 'wenge', name: 'Wenge', note: 'dark · straight grain', body: { tex: 'wenge', tone: '#30241d', roughness: .62, clearcoat: .4, clearcoatRoughness: .26, bump: 1.2 }, metal: 'silver', mat: 'rubber', led: '#ffb45c' },
  { id: 'smoked-oak', name: 'Smoked oak', note: 'fumed · open pore', body: { tex: 'smoked-oak', tone: '#514235', roughness: .82, clearcoat: .18, clearcoatRoughness: .42, bump: 1.6 }, metal: 'gunmetal', mat: 'felt', led: '#ffcf86' },
  { id: 'rosewood', name: 'Rosewood', note: 'rich · figured', body: { tex: 'rosewood', tone: '#4c2417', hues: .3, roughness: .5, clearcoat: .7, clearcoatRoughness: .14, bump: 1.1 }, metal: 'brass', mat: 'felt', led: '#ffa24a' },
  { id: 'oak', name: 'Natural oak', note: 'light · calm', body: { light: true, tex: 'oak', tone: '#cfad83', pbr: 'oak_veneer_01', turn: [.5, .5], repeat: .6, roughness: 1, normal: .6, clearcoat: .25, clearcoatRoughness: .4, bump: 1.6 }, metal: 'silver', mat: 'cork', led: '#ffd9a0' },
  { id: 'cream', name: 'Cream lacquer', note: 'satin · soft', body: { light: true, color: '#e6ddcd', roughness: .42, clearcoat: .7, clearcoatRoughness: .18 }, metal: 'brass', mat: 'felt', led: '#ffcf86' },
  { id: 'forest', name: 'Forest lacquer', note: 'deep · glossy', body: { color: '#26332b', roughness: .35, clearcoat: 1, clearcoatRoughness: .08 }, metal: 'brass', mat: 'rubber', led: '#ffcf86' },
  { id: 'black', name: 'Satin black', note: 'quiet · precise', body: { color: '#1f1f20', roughness: .5, clearcoat: .5, clearcoatRoughness: .3 }, metal: 'silver', mat: 'rubber', led: '#ff9a5a' },
  { id: 'aluminum', name: 'Brushed aluminum', note: 'cool · machined', body: { light: true, tex: 'aluminum', tone: '#acadb1', roughness: .38, metalness: 1, brushed: true }, metal: 'black', mat: 'rubber', led: '#9fd8ff' },
  { id: 'marble', name: 'Nero marble', note: 'stone · polished', body: { tex: 'marble', tone: '#171718', hues: 0, roughness: .18, clearcoat: .8, clearcoatRoughness: .06 }, metal: 'brass', mat: 'cork', led: '#ffcf86' },
];

// Record pressings. kind: solid | translucent | marble | splatter | picture | album
export const VINYLS = [
  { id: 'black', name: 'Black', swatch: '#141414', kind: 'solid', color: '#0b0b0c' },
  { id: 'smoke', name: 'Smoke', swatch: '#4a4a52', kind: 'translucent', color: '#25252a', opacity: .8 },
  { id: 'oxblood', name: 'Oxblood', swatch: '#6b111b', kind: 'translucent', color: '#54080f', opacity: .88 },
  { id: 'amber', name: 'Amber', swatch: '#b8721c', kind: 'translucent', color: '#8e4b05', opacity: .74 },
  { id: 'cream', name: 'Cream', swatch: '#e8dfcc', kind: 'solid', color: '#cdc2ab' },
  { id: 'marble', name: 'Marble', swatch: '#5d7f86', kind: 'marble', colors: ['#1f3f48', '#6f9aa1', '#e9e2d3'] },
  { id: 'splatter', name: 'Splatter', swatch: '#d9cdb8', kind: 'splatter', color: '#cabea8', colors: ['#1c1c1c', '#a83424', '#28526e'] },
  { id: 'album', name: 'Album color', swatch: 'conic-gradient(#b8721c, #6b111b, #2c5a78, #b8721c)', kind: 'album', opacity: .86 },
  { id: 'picture', name: 'Picture disc', swatch: 'linear-gradient(135deg, #e0a35a, #6b3a5a)', kind: 'picture' },
];

// Hardware finish: tonearm, headshell, platter rim, knobs and buttons. Chosen apart from the body. brushed: how much of the light
// a brushed face still sends back. Black is an anodised skin, not bare metal: metalness .84 leaves it a little colour of its own, so
// it stays black where it mirrors something dark and does not become a hole.
export const METALS = {
  silver: { name: 'Silver', color: '#d2d3d6', roughness: .24 },
  black: { name: 'Black', color: '#434347', roughness: .32, brushed: .66, metalness: .84 },
  brass: { name: 'Brass', color: '#dfbd80', roughness: .24 },
  gunmetal: { name: 'Gunmetal', color: '#83868c', roughness: .26 },
};

// Room backdrops. tone sets the interface text color over them. light tunes the deck's lighting on top
// of what the photo itself says (see Turntable.setRoom): a lamp's or tube's colour, a fire's flicker,
// and a hard window light through blinds, panes or leaves. keyAt is where the main light of the photo stands and sunAt where that sun
// does, read off the photo itself (which side the shadows on its walls lean to), in cm from the deck: x right, y up, z toward the camera,
// negative for a window behind the deck. wide: the light's size, as a tangent: .5 a whole window wall, .15 a lamp. near: how far it is (cm); a lamp's light falls off across the deck. fill: more light
// from around, for a deck with its back to the window. sky: the colour of the shade, as pale things look there in the photo; key goes with
// it. rimI: the glow from behind; too much greys the deck's top.
// seat: where the deck stands when you step back and see the whole room, read off the photo in fractions of its width and
// height. at: the middle of the deck's foot; horizon: the camera's eye level; size: the deck's width; yaw: how far
// it is turned, in degrees; gloss: how much the table mirrors. A photo with a table in front lends its own (grain: what
// brings its blurred top back into focus round the deck); where there is none, `table` puts one there, its far edge at `edge`.
// live: a room that is more than a photo: a place, modelled and lit (js/hearth), which takes over from its photo as soon as it has arrived. fov: its
// lens, where it is not the one all photos were taken with; shaded: its table has the deck's own shade in it already.
export const ROOMS = [
  { id: 'cream', name: 'Plain', tone: 'light', img: null, seat: { at: [.66, .8], horizon: .4, size: .4, yaw: 16, gloss: .06 }, light: { key: '#fff6ec', sky: '#fff6ee', fill: .9 } },
  { id: 'morning', name: 'Morning', tone: 'light', img: 'room-morning', seat: { at: [.62, .877], horizon: .5, size: .41, yaw: 16, gloss: .3, table: 'pale', edge: .765 }, light: { gobo: 'panes', sun: '#ffe3bd', sunI: 2.4, sunAt: [72, 62, 8], keyAt: [58, 58, 22], keyI: .5, boxI: .7, near: 180, sky: '#fffaf7' } },
  { id: 'japandi', name: 'Japandi', tone: 'light', img: 'room-japandi', seat: { at: [.63, .877], horizon: .5, size: .41, yaw: 16, gloss: .3, table: 'oak', edge: .77 }, light: { gobo: 'olive', sun: '#ffdda8', sunI: 1.7, sunAt: [66, 62, 8], keyAt: [54, 60, 22], keyI: .55, boxI: .8, near: 180, sky: '#f9faff' } },
  { id: 'sunroom', name: 'Sunroom', tone: 'light', img: 'room-sunroom', seat: { at: [.66, .877], horizon: .5, size: .40, yaw: 16, gloss: .25, table: 'pale', edge: .775 }, light: { gobo: 'leaves', sun: '#fff2dc', sunI: 2.7, sunAt: [70, 76, 8], keyAt: [56, 62, 20], keyI: .42, boxI: .65, near: 180, sky: '#fff9f8' } },
  { id: 'coast', name: 'Coast', tone: 'light', img: 'room-coast', seat: { at: [.64, .877], horizon: .5, size: .41, yaw: 16, gloss: .2, table: 'pale', edge: .775 }, light: { gobo: 'olive', sun: '#fff4e2', sunI: 2.8, sunAt: [-64, 66, 14], keyAt: [-52, 60, 22], keyI: .4, boxI: .6, sky: '#fbf6fa' } },
  { id: 'snow', name: 'Snow cabin', tone: 'light', img: 'room-snow', seat: { at: [.63, .862], horizon: .5, size: .41, yaw: 16, gloss: .22, grain: 'oak' }, light: { key: '#e2eaff', keyAt: [-12, 38, -48], wide: .5, fill: 1.35, keyI: .75, rim: '#e6eeff', rimI: 1.1, sky: '#f2f2f4' } },
  { id: 'loft', name: 'Loft', tone: 'dark', img: 'room-loft', seat: { at: [.63, .882], horizon: .52, size: .40, yaw: 16, gloss: .36, grain: 'stone' }, light: { key: '#eef1f6', keyAt: [8, 42, -50], wide: .5, fill: 2.4, keyI: .7, sky: '#faf4f0' } },
  { id: 'concrete', name: 'Concrete', tone: 'dark', img: 'room-concrete', seat: { at: [.62, .877], horizon: .52, size: .40, yaw: 16, gloss: .2, grain: 'stone' }, light: { key: '#f2f3f4', keyAt: [8, 72, -38], wide: .45, fill: 1.9, keyI: 1.05, sky: '#f9f3f4' } },
  { id: 'seventies', name: 'Seventies', tone: 'dark', img: 'room-seventies', seat: { at: [.66, .887], horizon: .53, size: .40, yaw: 16, gloss: .38, grain: 'walnut' }, light: { gobo: 'blinds', sun: '#ffad62', sunI: 4.6, sunAt: [-65, 70, -6], key: '#ffdaa8', keyAt: [-50, 60, 20], keyI: .5, boxI: .6, rimI: .55, sky: '#fffcd8' } },
  { id: 'desert', name: 'Desert', tone: 'dark', img: 'room-desert', seat: { at: [.62, .887], horizon: .54, size: .40, yaw: 16, gloss: .22, grain: 'stone' }, light: { gobo: 'panes', sun: '#ff9d5c', sunI: 4.2, sunAt: [-70, 52, -4], key: '#ffe0b0', keyAt: [-54, 54, 18], keyI: .44, boxI: .5, rimI: .55, sky: '#fffcd8' } },
  { id: 'rain', name: 'Rain', tone: 'dark', img: 'room-rain', seat: { at: [.63, .885], horizon: .42, size: .4, yaw: 22, gloss: .38, grain: 'walnut' }, light: { keyAt: [8, 40, -48], wide: .5, fill: 1.9, keyI: .5, sky: '#fbeceb' } },
  { id: 'reading', name: 'Reading nook', tone: 'dark', img: 'room-reading', seat: { at: [.66, .877], horizon: .5, size: .40, yaw: 16, gloss: .35, table: 'walnut', edge: .775 }, light: { key: '#ffc18b', keyAt: [-58, 52, 3], wide: .18, keyI: .92, rimI: .6, sky: '#ffdfbe' } },
  { id: 'library', name: 'Library', tone: 'dark', img: 'room-library', seat: { at: [.63, .902], horizon: .55, size: .39, yaw: 16, gloss: .55, grain: 'walnut' }, light: { key: '#ffc184', keyAt: [-60, 44, 6], wide: .14, rim: '#a9d9a4', boxI: .7, rimI: .5, fill: 1.25, sky: '#ffd9c0' } },
  { id: 'listening', name: 'Listening room', tone: 'dark', img: 'room-listening', seat: { at: [.66, .877], horizon: .5, size: .40, yaw: 16, gloss: .4, table: 'walnut', edge: .775 }, light: { key: '#ffbd80', keyAt: [-58, 48, 2], wide: .18, keyI: .92, rimI: .6, sky: '#ffdcb4' } },
  { id: 'bar', name: 'Late bar', tone: 'dark', img: 'room-bar', seat: { at: [.6, .867], horizon: .5, size: .40, yaw: 16, gloss: .45, grain: 'wenge' }, light: { key: '#ffbe80', keyAt: [-55, 66, 14], wide: .14, keyI: .7, boxI: .55, rimI: .9, fill: 1.5 } },
  { id: 'fireside', name: 'Fireside', tone: 'dark', img: 'room-fireside', live: 'hearth', seat: { at: [.66, .877], horizon: .47, size: .31, yaw: 15, fov: 38, gloss: .3, shaded: true }, light: { flicker: .35, key: '#ffc792', keyAt: [58, 40, -13], wide: .2, near: 90, rim: '#ff9d58', rimI: 1.3, rimAt: [-36, 17, -16], sky: '#ffe2c4' } },
  { id: 'fireplace', name: 'Fireplace', tone: 'dark', img: 'room-fireplace', seat: { at: [.66, .877], horizon: .5, size: .40, yaw: 16, gloss: .3, table: 'smoked', edge: .775 }, light: { flicker: 1, key: '#ffba82', keyAt: [-60, 38, -4], wide: .2, rimI: .6, sky: '#ffdcb8' } },
  { id: 'city', name: 'City night', tone: 'dark', img: 'room-city', seat: { at: [.62, .877], horizon: .5, size: .41, yaw: 16, gloss: .45, table: 'walnut', edge: .775 }, light: { key: '#ffc48f', keyAt: [-60, 46, 4], wide: .17, rim: '#c3cad6', rimI: .6, sky: '#ffe9d6' } },
  { id: 'neon', name: 'Neon', tone: 'dark', img: 'room-neon', seat: { at: [.63, .877], horizon: .5, size: .41, yaw: 16, gloss: .85, table: 'black', edge: .775 }, light: { key: '#ff92e0', keyAt: [-58, 50, -4], wide: .12, rim: '#78a4ff', keyI: 1.1, rimI: .6, shade: .7 } },
];

// tone: the top's average colour (linear), for the light it throws back at the deck; boards: how wide one is (cm), where it is not veneer.
// Table tops for the rooms without one. pbr: scanned set at Poly Haven, tex: the local picture until it arrives. The light ones keep to
// the picture: seen this flat, the relief of a scan turns pale grain into an engraving.
export const TABLES = {
  walnut: { tone: [.07, .038, .021], tex: 'walnut', tint: '#dcffff', pbr: 'black_walnut_veneer_02', cm: 110, roughness: .85, clearcoat: .35, clearcoatRoughness: .3, env: .3 },
  smoked: { tone: [.085, .05, .029], tex: 'smoked-oak', tint: '#ffffff', pbr: 'wood_table_worn', roughness: 1, clearcoat: .12, clearcoatRoughness: .5, env: .5 },
  oak: { tone: [.46, .31, .18], boards: 13, tex: 'oak', tint: '#d8c6ae', roughness: .7, clearcoat: .18, clearcoatRoughness: .4 },
  pale: { tone: [.55, .47, .39], boards: 14, tex: 'oak', tint: '#efe6d8', wash: .8, roughness: .74, clearcoat: .1, clearcoatRoughness: .5 },
  black: { tone: [.011, .008, .019], color: '#1c1626', roughness: .42, clearcoat: .7, clearcoatRoughness: .16, env: .14 },
};
