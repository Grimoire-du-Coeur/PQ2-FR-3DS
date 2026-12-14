"""Garde-fous des workflows GitHub Actions, sans dépendance (pas de PyYAML).

- chaque action tierce est épinglée sur un SHA de 40 caractères, suivi du
  numéro de version en commentaire ;
- aucun « ${{ ... }} » dans un script `run:` (risque d'injection de script) :
  les valeurs passent par `env:` ;
- Dependabot surveille github-actions et pip, et pytest est épinglé.

Aucun test ne lit de fichier du jeu.
"""

import re
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent

_USES = re.compile(r"^\s*(-\s*)?uses:\s*(\S+)(.*)$")
_EPINGLEE = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}\s+#\s*v\d+(\.\d+)*$")
_RUN = re.compile(r"^(\s*)(-\s*)?run:\s*(.*)$")
_BLOC = re.compile(r"^[|>][+-]?\d?[+-]?\s*(#.*)?$")


def _workflows():
    return sorted((RACINE / ".github" / "workflows").glob("*.yml"))


def _lignes_uses(texte):
    """Renvoie [(numéro, valeur après « uses: »)] ; ignore les actions locales."""
    trouvees = []
    for numero, ligne in enumerate(texte.splitlines(), 1):
        m = _USES.match(ligne)
        if m and not m.group(2).startswith("./"):
            trouvees.append((numero, (m.group(2) + m.group(3)).strip()))
    return trouvees


def _actions_non_epinglees(texte):
    return [(n, v) for n, v in _lignes_uses(texte) if not _EPINGLEE.match(v)]


def _interpolations_dans_run(texte):
    """Numéros des lignes d'un script `run:` qui contiennent « ${{ »."""
    lignes = texte.splitlines()
    hits = []
    i = 0
    while i < len(lignes):
        m = _RUN.match(lignes[i])
        i += 1
        if not m:
            continue
        valeur = m.group(3).strip()
        if not _BLOC.match(valeur):
            if "${{" in valeur:
                hits.append(i)
            continue
        indent = len(m.group(1)) + len(m.group(2) or "")
        while i < len(lignes):
            ligne = lignes[i]
            if ligne.strip() and len(ligne) - len(ligne.lstrip()) <= indent:
                break
            i += 1
            if "${{" in ligne:
                hits.append(i)
    return hits


def test_actions_epinglees_par_sha():
    """Toute action tierce est épinglée sur un SHA complet + commentaire de version."""
    total = 0
    fautifs = []
    for chemin in _workflows():
        texte = chemin.read_text(encoding="utf-8")
        total += len(_lignes_uses(texte))
        fautifs += [f"{chemin.name}:{n} ({v})" for n, v in _actions_non_epinglees(texte)]
    assert total > 0, "aucune ligne « uses: » trouvée : le test ne vérifie rien"
    assert not fautifs, "actions non épinglées par SHA : " + ", ".join(fautifs)


def test_pas_d_interpolation_dans_les_scripts():
    """Aucun « ${{ » dans un `run:` : passer par `env:` (injection de script)."""
    fautifs = []
    for chemin in _workflows():
        texte = chemin.read_text(encoding="utf-8")
        fautifs += [f"{chemin.name}:{n}" for n in _interpolations_dans_run(texte)]
    assert not fautifs, "interpolation « ${{ » dans un script run: " + ", ".join(fautifs)


def test_dependabot_surveille_actions_et_pip():
    """Dependabot suit github-actions et pip ; pytest est épinglé dans requirements-dev.txt."""
    dependabot = RACINE / ".github" / "dependabot.yml"
    assert dependabot.is_file(), "fichier .github/dependabot.yml absent"
    texte = dependabot.read_text(encoding="utf-8")
    assert re.search(r"package-ecosystem:\s*[\"']?github-actions", texte), "github-actions non surveillé"
    assert re.search(r"package-ecosystem:\s*[\"']?pip", texte), "pip non surveillé"
    dev = RACINE / "requirements-dev.txt"
    assert dev.is_file(), "requirements-dev.txt absent"
    assert re.search(r"^pytest==\d", dev.read_text(encoding="utf-8"), re.M), "pytest non épinglé (pytest==X.Y.Z)"


# --- Les détecteurs eux-mêmes, sur des YAML en ligne -------------------------


def test_detecteur_interpolation_en_ligne():
    assert _interpolations_dans_run("steps:\n  - run: echo ${{ x }}\n") == [2]


def test_detecteur_ignore_env():
    texte = "    steps:\n      - run: echo \"$X\"\n        env:\n          X: ${{ x }}\n"
    assert _interpolations_dans_run(texte) == []


def test_detecteur_bloc_s_arrete_a_la_cle_suivante():
    texte = (
        "      - run: |\n"
        "          echo a\n"
        "\n"
        "          echo ${{ x }}\n"
        "        env:\n"
        "          Y: ${{ y }}\n"
    )
    assert _interpolations_dans_run(texte) == [4]


def test_detecteur_uses():
    sha = "a" * 40
    bon = f"      - uses: actions/checkout@{sha} # v4.2.1\n      - uses: ./local\n"
    assert _actions_non_epinglees(bon) == []
    assert len(_lignes_uses(bon)) == 1
    assert [n for n, _ in _actions_non_epinglees("      - uses: actions/checkout@v4\n")] == [1]
    assert _actions_non_epinglees(f"      - uses: a/b@{sha}\n") != []
