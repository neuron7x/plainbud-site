#!/usr/bin/env bash
# Граф доріг, індекс поселень і числова перевірка з одного екстракту OSM — той самий скрипт для передпольотної проби на
# малому екстракті, для повної збірки (geo-build.yml) і для репетиції на комп'ютері розробника. Fail-closed.
#
#   graph.sh <екстракт.osm.pbf> <каталог результату> <еталон.json> <мін. поселень> <мін. міст> [мін. обмежень] [мін. областей] [мін. громад]
#   STAGES="graph places overlays roads verify coverage" (типово всі); ROADS_MIN — мін. проїзних ліній із тегами ознак (100000); COVERAGE_MIN — мін. частка міст і селищ, досяжних легковим (0,98): places і overlays потребують osmium-tool; graph і verify — лише pyvalhalla на PATH.
set -euo pipefail
pbf=$(realpath "$1"); out=$(realpath -m "$2"); ref=$(realpath "$3"); min_places=$4; min_cities=$5
min_restr=${6:-3000}; min_oblast=${7:-24}; min_hromada=${8:-1300}
here=$(cd -P -- "$(dirname -- "$0")" && pwd)
stages=${STAGES:-graph places overlays roads verify coverage}
mkdir -p "$out"
work=$(mktemp -d "$out/.work.XXXXXX"); trap 'rm -rf "$work"' EXIT

if [[ " $stages " == *" graph "* ]]; then
  # pyvalhalla 3.9: valhalla_build_config пише повну конфігурацію; каталог тайлів мусить існувати до збірки.
  mkdir -p "$work/tiles"
  valhalla_build_config --mjolnir-tile-dir "$work/tiles" --mjolnir-tile-extract "$out/valhalla_tiles.tar" > "$work/valhalla.json"
  valhalla_build_tiles -c "$work/valhalla.json" "$pbf" > "$work/build.log" 2>&1 || { tail -40 "$work/build.log"; exit 1; }
  [ -n "$(find "$work/tiles" -name '*.gph' -print -quit)" ] || { echo 'graph: жодного тайла'; exit 1; }
  valhalla_build_extract -c "$work/valhalla.json" -v --overwrite
  test -s "$out/valhalla_tiles.tar"
fi
if [[ " $stages " == *" places "* ]]; then
  osmium tags-filter "$pbf" n/place=city,town,village,hamlet -o "$work/places.osm.pbf"
  osmium export "$work/places.osm.pbf" -f geojsonseq -x print_record_separator=false --geometry-types=point \
    | python "$here/places.py" --out "$out/places.json" --min "$min_places" --min-cities "$min_cities"
fi
if [[ " $stages " == *" overlays "* ]]; then
  # знаки обмежень (висота, ширина, довжина, маса, вісь, заборона вантажним) і межі областей, районів, громад
  osmium tags-filter "$pbf" nw/maxheight nw/maxwidth nw/maxlength nw/maxweight nw/maxaxleload w/hgv=no -o "$work/restr.osm.pbf"
  osmium export "$work/restr.osm.pbf" -f geojsonseq -x print_record_separator=false --geometry-types=point,linestring \
    | python "$here/overlays.py" restrictions --out "$out/restrictions.json" --min "$min_restr"
  # фізичні перешкоди: бетонні блоки/плити (воєнні), завали — barrier=block/jersey_barrier/debris
  osmium tags-filter "$pbf" nw/barrier=block,jersey_barrier,debris -o "$work/barriers.osm.pbf"
  osmium export "$work/barriers.osm.pbf" -f geojsonseq -x print_record_separator=false --geometry-types=point,linestring \
    | python "$here/overlays.py" barriers --out "$out/barriers.json" --min-barriers "${BARRIERS_MIN:-200}"
  osmium tags-filter "$pbf" r/admin_level=4,6,7 -o "$work/admin.osm.pbf"
  osmium export "$work/admin.osm.pbf" -f geojsonseq -x print_record_separator=false --geometry-types=polygon \
    | python "$here/overlays.py" admin --out "$out/admin.json" --min-oblast "$min_oblast" --min-hromada "$min_hromada"
fi
if [[ " $stages " == *" roads "* ]]; then
  # справжні теги проїзних ліній (матеріал і стан покриття, смуги, обмеження, мости): ключ — ідентифікатор лінії OSM,
  # який рушій називає під точкою; геометрія не потрібна, тому без вузлів (-R) і текстом OPL
  osmium tags-filter "$pbf" w/highway -R -o "$work/roads.osm.pbf"
  osmium cat "$work/roads.osm.pbf" -t way -f opl | python "$here/roads.py" --out "$out/roads.sqlite" --min "${ROADS_MIN:-100000}"
fi
if [[ " $stages " == *" verify "* ]]; then
  python "$here/verify_routes.py" --tiles "$out/valhalla_tiles.tar" --reference "$ref" --out "$out/route-check.json"
fi
if [[ " $stages " == *" coverage "* ]]; then
  # зв'язність графа: маршрут від бази до кожного міста й селища (легковий — ворота, автопоїзд — звіт)
  python "$here/coverage.py" --tiles "$out/valhalla_tiles.tar" --places "$out/places.json" --out "$out/coverage.json" --min-auto "${COVERAGE_MIN:-0.98}"
fi
