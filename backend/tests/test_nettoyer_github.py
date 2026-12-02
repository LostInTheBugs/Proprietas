"""scripts/nettoyer-github.sh : garder les 3 dernières versions (releases + images GHCR).

Réseau simulé : `gh` et `docker` sont des exécutables factices placés en tête de PATH ;
le script tourne réellement en DRY_RUN=1 et l'on vérifie ce qu'il supprimerait.
"""
import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[2]
SCRIPT = RACINE / "scripts" / "nettoyer-github.sh"


def _versions(n: int) -> list[tuple[str, str, str, str]]:
    """n versions publiées, de la plus ancienne à la plus récente, plus un manifeste enfant."""
    out = [(str(100 + i), f"sha256:image{i}", f"2026-11-0{i}T10:00:00Z", f"2026.11.00{i}")
           for i in range(1, n + 1)]
    # Manifeste enfant (image par plateforme) de l'index 003 : sans tag et plus ancien que la
    # limite, il doit être conservé.
    out.append(("99", "sha256:child", "2026-01-01T00:00:00Z", ""))
    return out


def _lancer(tmp_path: Path, n: int, tag: str) -> str:
    versions = _versions(n)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    tags = [v[3] for v in versions if v[3]]
    tsv = "\n".join("\t".join(v) for v in versions)
    gh = bin_dir / "gh"
    gh.write_text(
        "#!/usr/bin/env python3\n"
        "import sys\n"
        "args = sys.argv[1:]\n"
        "joined = ' '.join(args)\n"
        f"TAGS = {json.dumps(chr(10).join(tags))}\n"
        f"TSV = {json.dumps(tsv)}\n"
        "if args[:2] == ['release', 'view']:\n"
        "    sys.exit(0)\n"
        "if 'users/Test' in joined:\n"
        "    print('Organization')\n"
        "elif '/releases?per_page=100' in joined:\n"
        "    print(TAGS)\n"
        "elif 'packages/container' in joined and '/versions' in joined:\n"
        "    print(TSV)\n"
        "sys.exit(0)\n",
        encoding="utf-8")
    docker = bin_dir / "docker"
    docker.write_text(
        "#!/usr/bin/env python3\n"
        "print('{\"manifests\": [{\"digest\": \"sha256:child\"}]}')\n",
        encoding="utf-8")
    for exe in (gh, docker):
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "DRY_RUN": "1",
           "GH_REPO": "Test/Proprietas", "PAQUET": "proprietas"}
    proc = subprocess.run(["bash", str(SCRIPT), tag], capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq requis par le script")
def test_cinq_versions_supprime_les_deux_plus_anciennes(tmp_path):
    sortie = _lancer(tmp_path, 5, "2026.11.005")
    assert "release 2026.11.001 supprimée" in sortie
    assert "release 2026.11.002 supprimée" in sortie
    assert "release 2026.11.003" not in sortie
    assert "image 2026.11.001 (sha256:image1) supprimée" in sortie
    assert "image 2026.11.002 (sha256:image2) supprimée" in sortie
    assert "image 2026.11.003" not in sortie
    assert "sans tag" not in sortie                    # manifeste enfant conservé
    assert "releases : 2 supprimée(s), 3 gardée(s)" in sortie
    assert "images : 2 supprimée(s), 3 gardée(s)" in sortie


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq requis par le script")
def test_trois_versions_ne_supprime_rien(tmp_path):
    sortie = _lancer(tmp_path, 3, "2026.11.003")
    assert "releases : 0 supprimée(s), 3 gardée(s)" in sortie
    assert "images : 0 supprimée(s), 3 gardée(s)" in sortie
