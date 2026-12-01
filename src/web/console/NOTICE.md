# Third-party components

## AI Elements Persona

- Source: https://github.com/vercel/ai-elements
- License: Apache License 2.0
- Changes in this repository: only the halo variant is kept; the Rive asset is
  served locally from `public/rive/halo-2.0.riv` instead of Vercel Blob; `cn` is
  re-implemented here; the remaining state-binding logic is unchanged.
- Files: `src/components/Persona.tsx`, `public/rive/halo-2.0.riv`

## Rive runtime

- Package: `@rive-app/react-webgl2`
- License: MIT

## MiSans

- Source: https://hyperos.mi.com/font
- Rights holder: Xiaomi Inc.
- License: MiSans Font Intellectual Property License Agreement (free for
  commercial use with attribution; no modification or renaming; no standalone
  redistribution of the font files)
- Use in this repository: the font files are not committed. Put them in
  `frontend/public/fonts/` (see the `README.md` in that directory); the build
  copies them into `src/web/console/fonts/`. They serve the local console only
  and are never redistributed.
- Files: `src/styles.css` (the `@font-face` block at the top and `--mus-font` on
  `.mus`)
