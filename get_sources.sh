#!/bin/bash
# Downloads the source code of every part listed in sources.tsv into sources/ and checks its SHA-256.
set -uo pipefail
cd "$(dirname "$0")"
bad=0
while IFS=$'\t' read -r used part version license file url sha; do
  [ "$used" = used_in ] && continue
  dir="sources/$used"; mkdir -p "$dir"
  if [ ! -f "$dir/$file" ]; then
    curl -sSfL --retry 2 "$url" -o "$dir/$file.part" && mv "$dir/$file.part" "$dir/$file" || { echo "✗ couldn't get $part: $url"; bad=1; continue; }
  fi
  got="$(shasum -a 256 "$dir/$file" | cut -d' ' -f1)"
  if [ -z "$sha" ]; then echo "? $part $version: no checksum listed, got $got"; bad=1
  elif [ "$got" != "$sha" ]; then echo "✗ $part $version: the checksum doesn't match"; bad=1
  else echo "✓ $part $version"; fi
done < sources.tsv
exit $bad
