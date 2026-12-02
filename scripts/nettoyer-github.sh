#!/usr/bin/env bash
# Ne garde sur GitHub que les 3 dernières versions : la release et l'image GHCR du tag publié
# et des 2 versions précédentes. Seules les versions plus anciennes sont supprimées.
#   scripts/nettoyer-github.sh <tag>            supprime
#   DRY_RUN=1 scripts/nettoyer-github.sh <tag>  affiche seulement ce qui serait supprimé
# GARDER=<n> change le nombre de versions gardées (3 par défaut).
# Les tags git sont TOUJOURS conservés (historique, stratégie « build » des serveurs).
# Une version plus récente que <tag> (publiée entre-temps) n'est jamais touchée. Les serveurs
# gardent l'image qu'ils ont déjà téléchargée. Appelé par .github/workflows/release.yml
# (job « nettoyage »), après la publication de l'image de <tag>.
# Besoins : gh (GH_TOKEN avec contents:write + packages:write, GH_REPO=propriétaire/dépôt), jq,
# docker buildx (lecture de l'index de l'image).
set -euo pipefail
TAG="${1:?usage : nettoyer-github.sh <tag>}"
REPO="${GH_REPO:?GH_REPO manquant (ex. LostInTheBugs/Proprietas)}"
OWNER="${REPO%%/*}"
PAQUET="${PAQUET:-proprietas}"
IMAGE="ghcr.io/$(echo "$OWNER" | tr 'A-Z' 'a-z')/$PAQUET"
DRY="${DRY_RUN:-0}"
GARDER="${GARDER:-3}"       # versions gardées, tag publié compris

plus_ancien_que() {  # vrai si la version $1 est strictement antérieure à $2
  [ "$1" != "$2" ] && [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | head -1)" = "$1" ]
}

action() {  # $1 = description, puis la commande
  local quoi="$1"; shift
  if [ "$DRY" = "1" ]; then echo "[simulation] $quoi"; else "$@" >/dev/null; echo "$quoi"; fi
}

# ---------- Images GHCR (la liste donne aussi les tags réellement publiés)
if [ "$(gh api "users/$OWNER" --jq .type)" = "Organization" ]; then BASE="orgs/$OWNER"; else BASE="users/$OWNER"; fi
URL="$BASE/packages/container/$PAQUET/versions"
VERSIONS=$(gh api --paginate "$URL?per_page=100" \
  --jq '.[] | [.id, .name, .created_at, ((.metadata.container.tags // []) | join(","))] | @tsv')
TAGS_PUBLIES=$(printf '%s\n' "$VERSIONS" \
  | awk -F'\t' '{n=split($4,a,","); for(i=1;i<=n;i++) if (a[i] ~ /^[0-9]{4}\.[0-9]{2}\.[0-9]{3}(-c[0-9]+)?$/) print a[i]}' \
  | sort -Vu)
# Le tag publié et les GARDER-1 tags immédiatement précédents (les plus récents après <tag>
# restent protégés par la comparaison de dates plus bas).
KEEP_TAGS=$(printf '%s\n' "$TAGS_PUBLIES" | awk -v t="$TAG" -v n="$GARDER" '
  { ligne[NR] = $0 }
  END { for (i = 1; i <= NR; i++) if (ligne[i] == t) {
          for (j = i - n + 1; j <= i; j++) if (j >= 1) print ligne[j]
          exit
        } }')
printf '%s\n' "$KEEP_TAGS" | grep -qxF "$TAG" \
  || { echo "image $TAG introuvable sur GHCR : rien n'est supprimé" >&2; exit 1; }
NB_GARDES=$(printf '%s\n' "$KEEP_TAGS" | grep -c .)
MIN_KEEP=$(printf '%s\n' "$KEEP_TAGS" | sort -V | head -1)

# Date de l'image gardée la plus ancienne : tout ce qui est plus vieux peut partir.
DATE_MIN=""
while IFS= read -r t; do
  [ -n "$t" ] || continue
  d=$(printf '%s\n' "$VERSIONS" | awk -F'\t' -v t="$t" \
      '{n=split($4,a,","); for(i=1;i<=n;i++) if (a[i]==t) {print $3; exit}}')
  [ -n "$d" ] || continue
  if [ -z "$DATE_MIN" ] || [[ "$d" < "$DATE_MIN" ]]; then DATE_MIN="$d"; fi
done <<< "$KEEP_TAGS"

# Manifestes référencés par les images gardées (index : image par plateforme, attestation) : à garder.
ENFANTS=""
while IFS= read -r t; do
  [ -n "$t" ] || continue
  ENFANTS+="$(docker buildx imagetools inspect --raw "$IMAGE:$t" 2>/dev/null \
    | jq -r '.manifests[]?.digest' || true)"$'\n'
done <<< "$KEEP_TAGS"

# ---------- Releases (le tag git reste : pas de --cleanup-tag)
gh release view "$TAG" --repo "$REPO" >/dev/null   # la release du tag doit exister
n=0
while read -r t; do
  [ -n "$t" ] || continue
  if plus_ancien_que "$t" "$MIN_KEEP"; then
    action "release $t supprimée" gh release delete "$t" --repo "$REPO" --yes
    n=$((n + 1))
  fi
done < <(gh api --paginate "repos/$REPO/releases?per_page=100" --jq '.[].tag_name')
echo "releases : $n supprimée(s), $NB_GARDES gardée(s)"

# ---------- Images GHCR : garder les GARDER plus récentes et les manifestes enfants
n=0
while IFS=$'\t' read -r id digest cree tags; do
  [ -n "$id" ] || continue
  garde=0
  IFS=',' read -ra ts <<< "$tags"
  for t in "${ts[@]}"; do
    [ -n "$t" ] || continue
    if printf '%s\n' "$KEEP_TAGS" | grep -qxF "$t"; then garde=1; break; fi
  done
  [ "$garde" = "1" ] && continue
  printf '%s\n' "$ENFANTS" | grep -qxF "$digest" && continue
  [[ "$cree" < "$DATE_MIN" ]] || continue          # plus récente que la plus ancienne gardée
  action "image ${tags:-sans tag} ($digest) supprimée" gh api -X DELETE "$URL/$id"
  n=$((n + 1))
done <<< "$VERSIONS"
echo "images : $n supprimée(s), $NB_GARDES gardée(s)"
