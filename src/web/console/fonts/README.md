# Console fonts

The `.woff2` files are not committed: the MiSans license is "free for commercial
use, attribution required, no modification, no renaming, no standalone
redistribution". This repository keeps only this note; you drop the font files
here yourself and the build copies them into `src/web/console/fonts/`.

## The two files you need

| File | Used for | Where |
|---|---|---|
| `MiSans-Regular.woff2` | body text, lyrics, metadata (400) | `MiSans/woff2/` in the official package |
| `MiSans-Demibold.woff2` | headings and emphasis (600) | `MiSans/woff2/` in the official package |

Download: <https://hyperos.mi.com/font/download> → MiSans → download all → extract
`MiSans/woff2/`.

Two weights are enough: the console uses 400 and 600, everything else is
synthesized by the browser. Other weights work too, as long as the
`font-weight` in the `@font-face` block of `src/styles.css` matches.

## License

- Rights holder: Xiaomi Inc.
- License: MiSans Font Intellectual Property License Agreement
- Requirements: credit MiSans inside the software (already done in
  `public/NOTICE.md`); do not rename or modify the glyphs; do not redistribute
  the font files on their own. This directory serves this machine's local
  console only.

## Without the files

The console falls back to a system sans-serif stack (Microsoft YaHei on Windows).
The layout is unchanged, only the letterforms differ.
