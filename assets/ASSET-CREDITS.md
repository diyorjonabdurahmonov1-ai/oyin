# Free 3D asset credits and licences

Qirol Shahar uses the following genuine, downloadable 3D assets. The models are bundled with this game; they are not remote preview images.

## People — Ara 3D Gen

- Generator: [Ara 3D Gen](https://github.com/olatunde85/3d-gen), version 0.22.0.
- Base human source data: MakeHuman, dedicated to the public domain under CC0 1.0.
- Rig and motion clips: the Ara 3D Gen source project documents its built-in motion-capture sources and clip export.
- Generated format: GLB, with a game rig and selected locomotion, shooter and emote animations.
- Generator code licence: MIT.
- Asset-use notes: Ara 3D Gen's project describes its MakeHuman-based character exports as free for commercial use. The character source data is CC0. Keep this credit file with redistributed builds.

- Required CMU acknowledgement for the bundled motion-capture clips: “The data used in this project was obtained from mocap.cs.cmu.edu. The database was created with funding from NSF EIA-0196217.”

## Vehicle — Spectral GT RS

- Model: [Spectral GT RS](https://github.com/JaronKBragg7337/spectral-gt-rs).
- File: `assets/vehicles/spectral_gt_rs.glb`.
- Licence: CC0 1.0 Universal (public domain dedication).
- Model characteristics documented by its author: separate body panels, glass, trim, wheels/brakes, cockpit, lights, mechanical details, material work and four named animation clips.
- The source model is authored with its front facing +X; the game loader rotates it into the road-forward direction.

## Vehicle audio — six RPM engine loops

- Source: [OpenGameArt — racing car engine sound loops](https://opengameart.org/content/racing-car-engine-sound-loops).
- Licence: CC0 1.0 (public-domain dedication).
- Bundled files: `assets/audio/engine/loop_0.wav`, `loop_1_0.wav`, `loop_2_0.wav`, `loop_3_0.wav`, `loop_4_0.wav`, and `loop_5_0.wav`.
- Runtime: the six recorded RPM layers are crossfaded by vehicle speed and throttle, spatialized around the player, with a quieter procedural layer retained for low-frequency body and fallback.

## Runtime

- Three.js and its GLTFLoader are distributed under their own upstream licence.
- This game does not sell or claim ownership of the third-party source models.

## Photo textures (assets/tex)
- Building facades, asphalt, paving stones, grass: ambientCG (https://ambientcg.com) — Facade001, Facade018A/B, Facade019A/B, Facade020A/B, Asphalt031, PavingStones128, Grass004. License: CC0.
- Sky panorama for reflections: Poly Haven "Kloofendal 48d Partly Cloudy (Pure Sky)" (https://polyhaven.com). License: CC0.
- Leaves (LeafSet024) and bark (Bark007): ambientCG, CC0. Leaf-cluster atlas composed from it.
- Street props (assets/props): Poly Haven models painted_wooden_bench, metal_trash_can, fire_hydrant, planter_box_01, utility_box_01, exterior_aircon_unit — CC0, simplified for real-time use.

## Footstep sounds (assets/sfx)
- "Different steps on wood, stone, leaves, gravel and mud" by Kevin Dahl ([kdd]) on OpenGameArt (https://opengameart.org/content/different-steps-on-wood-stone-leaves-gravel-and-mud). License: CC0. Trimmed, normalised and converted to mono MP3.

## GAI voice lines

- `vox/gai_*.mp3`, `vox/taxi_*.mp3`: generated with VoiceLab (voicelab.uz) Uzbek text-to-speech, voices "Akmal", "Azizbek" and "Dilzoda", model lison-v2, using the game owner's account.
