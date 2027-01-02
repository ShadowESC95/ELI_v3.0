# How every PDF of the documents looks: fonts that hold the lines of the drawings, symbols a PDF font has not as words
# (pandoc_pdf_glyphs.lua), the diagrams drawn (pandoc_pdf_diagrams.lua), the version and the month. Sourced by both PDF builders; needs $ROOT.
# shellcheck shell=bash disable=SC2034
VERSION="$(grep -E '^version' "$ROOT/pyproject.toml" | head -1 | awk -F'"' '{print $2}')"
DATE="$(date +'%B %Y')"

FONT_ARGS=()
FONTS="$(fc-list 2>/dev/null || true)"
case "$FONTS" in *DejaVuSansMono*) FONT_ARGS+=(-V monofont="DejaVu Sans Mono" -V monofontoptions="Scale=0.85") ;; esac
case "$FONTS" in *DejaVuSerif*) FONT_ARGS+=(-V mainfont="DejaVu Serif" -V mainfontoptions="Scale=0.92") ;; esac
LOOK_ARGS=(--pdf-engine=xelatex --lua-filter="$ROOT/scripts/pandoc_pdf_diagrams.lua" --lua-filter="$ROOT/scripts/pandoc_pdf_glyphs.lua"
  ${FONT_ARGS[@]+"${FONT_ARGS[@]}"}
  -V geometry:margin=0.9in -V fontsize=10pt -V documentclass=article
  -V colorlinks=true -V linkcolor=blue -V urlcolor=blue --toc --toc-depth=2
  -V subtitle="ELI v$VERSION" -V date="$DATE")
