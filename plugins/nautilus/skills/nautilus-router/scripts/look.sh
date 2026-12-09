#!/usr/bin/env bash
# One bounded look at the working directory, for the router's classification:
# every top-level directory; up to five subdirectories of each, sixty in all; every
# marker the router names, four levels deep, one line per marker (many files of one
# kind collapse to `dir/*.ext`); the dependency files that name a simulator; the
# opening lines of each README two levels deep. Hidden directories other than
# `.nautilus` are skipped, and unreadable ones are passed over in silence.
shopt -s nullglob nocaseglob
ls -d */ 2>/dev/null
ls -d */*/ 2>/dev/null | awk -F/ 'n[$1]++ < 5' | head -n 60
find . -maxdepth 4 \( -name '.*' ! -name . ! -name .nautilus -prune \) -o \( -name '*.hdf5' \
  -o -name '*.zarr' -o -name '*.safetensors' -o -path '*/data/chunk-*' -o -path '*/meta/info.json' \
  -o -name snapshots -o -name checkpoints -o -name envs -o -name tasks \
  -o -name benchmark-spec.json -o -name policy_server.py \) -prune -print 2>/dev/null \
  | sed -E 's#/[^/]*\.(hdf5|safetensors)$#/*.\1#' | sort -u | head -n 60
grep -lisE 'mujoco|isaac|sapien' {,*/,*/*/}{pyproject.toml,setup.py,requirements*.txt} \
  2>/dev/null | head -n 20
for f in README* */README* */*/README*; do
  [ -f "$f" ] && printf '== %s\n%s\n' "$f" "$(head -n 4 "$f" 2>/dev/null)"
done | head -n 80
exit 0
