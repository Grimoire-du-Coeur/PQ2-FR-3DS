"""Garde-fous des workflows GitHub Actions, sans dépendance (pas de PyYAML).

- chaque action tierce est épinglée sur un SHA de 40 caractères, suivi du
  numéro de version en commentaire ;
- aucun « ${{ ... }} » dans un script `run:` (risque d'injection de script) :
  les valeurs passent par `env:` ;
- Dependabot surveille github-actions et pip, et pytest et ruff sont épinglés ;
- valider.yml garde les trois vérifications exigées par la protection de main
  (traductions, outils, sans-donnees-du-jeu) ;
- suivi.yml démarre par `workflow_run` sur Valider, jamais par
  `pull_request_target`, et ne lit jamais la tête de la proposition.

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


def _sans_commentaires(texte):
    """Retire les commentaires pleine ligne et ceux en fin de ligne (« ␣# ... »)."""
    lignes = []
    for ligne in texte.splitlines():
        if re.match(r"^\s*#", ligne):
            continue
        lignes.append(re.sub(r"\s+#.*$", "", ligne))
    return "\n".join(lignes) + "\n"


def _indentation(ligne):
    return len(ligne) - len(ligne.lstrip())


def _declencheurs(texte):
    """Bloc `on:` -> {clé: texte du bloc de cette clé} (clés à 2 espaces)."""
    lignes = texte.splitlines()
    debut = next((i for i, l in enumerate(lignes) if re.match(r"^on:\s*$", l)), None)
    if debut is None:
        return {}
    corps = []
    for ligne in lignes[debut + 1:]:
        if ligne.strip() and _indentation(ligne) == 0:
            break
        corps.append(ligne)
    blocs = {}
    cle = None
    for ligne in corps:
        m = re.match(r"^  ([A-Za-z_]+):", ligne)
        if m:
            cle = m.group(1)
            blocs[cle] = ligne
        elif cle is not None:
            blocs[cle] += "\n" + ligne
    return blocs


def _workflows_ecoutes(bloc):
    """Noms listés sous `workflows:` d'un bloc workflow_run (forme [..] ou tirets)."""
    m = re.search(r"workflows:\s*\[(.*?)\]", bloc)
    if m:
        noms = [n.strip().strip("\"'").strip() for n in m.group(1).split(",")]
        return [n for n in noms if n]
    lignes = bloc.splitlines()
    noms = []
    for i, ligne in enumerate(lignes):
        if re.match(r"^\s*workflows:\s*$", ligne):
            for suite in lignes[i + 1:]:
                d = re.match(r"^\s*-\s*[\"']?(.+?)[\"']?\s*$", suite)
                if not d:
                    break
                noms.append(d.group(1))
            break
    return noms


def _nom(texte):
    m = re.search(r"^name:\s*(.+?)\s*$", texte, re.MULTILINE)
    return m.group(1).strip("\"'") if m else None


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
    """Dependabot suit github-actions et pip ; pytest et ruff sont épinglés dans requirements-dev.txt."""
    dependabot = RACINE / ".github" / "dependabot.yml"
    assert dependabot.is_file(), "fichier .github/dependabot.yml absent"
    texte = dependabot.read_text(encoding="utf-8")
    assert re.search(r"package-ecosystem:\s*[\"']?github-actions", texte), "github-actions non surveillé"
    assert re.search(r"package-ecosystem:\s*[\"']?pip", texte), "pip non surveillé"
    dev = RACINE / "requirements-dev.txt"
    assert dev.is_file(), "requirements-dev.txt absent"
    texte_dev = dev.read_text(encoding="utf-8")
    assert re.search(r"^pytest==\d", texte_dev, re.MULTILINE), "pytest non épinglé (pytest==X.Y.Z)"
    assert re.search(r"^ruff==\d", texte_dev, re.MULTILINE), "ruff non épinglé (ruff==X.Y.Z)"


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


# --- suivi.yml : déclenché par workflow_run, jamais par le code de la proposition ---


def _suivi():
    return (RACINE / ".github" / "workflows" / "suivi.yml").read_text(encoding="utf-8")


def _refs_checkout(texte):
    """[valeur de `ref:`] pour chaque étape `actions/checkout` (None si absent)."""
    lignes = texte.splitlines()
    refs = []
    for i, ligne in enumerate(lignes):
        m = _USES.match(ligne)
        if not m or not m.group(2).startswith("actions/checkout@"):
            continue
        tiret = _indentation(ligne) if m.group(1) else _indentation(ligne) - 2
        ref = None
        for suite in lignes[i + 1:]:
            if suite.strip() and _indentation(suite) <= tiret and suite.lstrip().startswith("-"):
                break
            r = re.match(r"^\s*ref:\s*(.*?)\s*$", suite)
            if r:
                ref = r.group(1).strip("\"'")
        refs.append(ref)
    return refs


def _permissions_du_job(texte):
    """{(portée, valeur)} du bloc `permissions:` indenté, situé après `jobs:`."""
    lignes = texte.splitlines()
    debut = next((i for i, l in enumerate(lignes) if re.match(r"^jobs:\s*$", l)), None)
    assert debut is not None, "bloc jobs: absent"
    paires = set()
    for i in range(debut + 1, len(lignes)):
        m = re.match(r"^(\s+)permissions:\s*$", lignes[i])
        if not m:
            continue
        for suite in lignes[i + 1:]:
            if suite.strip() and _indentation(suite) <= len(m.group(1)):
                break
            p = re.match(r"^\s+([\w-]+):\s*(\S+)\s*$", suite)
            if p:
                paires.add((p.group(1), p.group(2)))
    return paires


def test_suivi_se_declenche_par_workflow_run_sur_valider():
    """suivi.yml écoute la fin de Valider, pas pull_request(_target)."""
    texte = _sans_commentaires(_suivi())
    declencheurs = _declencheurs(texte)
    assert "pull_request_target" not in declencheurs
    assert "pull_request" not in declencheurs
    assert re.search(r"^\s*pull_request_target\s*:", texte, re.MULTILINE) is None
    assert "workflow_run" in declencheurs, "déclencheur workflow_run absent"
    bloc = declencheurs["workflow_run"]
    valider = _nom((RACINE / ".github" / "workflows" / "valider.yml").read_text(encoding="utf-8"))
    assert valider == "Valider"
    assert _workflows_ecoutes(bloc) == [valider]
    types = re.search(r"types:\s*(.*)", bloc)
    assert types and "completed" in types.group(1), "types: [completed] attendu"
    for cle in ("push", "schedule", "workflow_dispatch"):
        assert cle in declencheurs, f"déclencheur {cle} disparu"


def test_suivi_ne_touche_jamais_au_code_de_la_proposition():
    """Ni head_sha/head_branch ni lecture de l'événement ; checkout de main seulement."""
    texte = _sans_commentaires(_suivi())
    interdits = [
        "head_sha", "head_branch", "head_repository", "head_commit",
        "github.head_ref", "pull_request.head", "refs/pull/", "github.event.workflow_run",
    ]
    presents = [mot for mot in interdits if mot in texte]
    assert not presents, "suivi.yml lit la tête de la proposition : " + ", ".join(presents)
    refs = _refs_checkout(texte)
    assert refs, "aucun actions/checkout trouvé : le test ne vérifie rien"
    assert all(r == "main" for r in refs), f"checkout autre que main : {refs}"


def test_suivi_permissions_minimales():
    """Aucun droit au niveau du workflow ; le job n'a que contents: write et pull-requests: read."""
    texte = _sans_commentaires(_suivi())
    assert re.search(r"^permissions:\s*\{\}\s*$", texte, re.MULTILINE), "« permissions: {} » attendu en tête"
    assert _permissions_du_job(texte) == {("contents", "write"), ("pull-requests", "read")}
    assert "write-all" not in texte


def test_suivi_serialise():
    """Une seule exécution à la fois, la plus récente remplace la précédente."""
    texte = _sans_commentaires(_suivi())
    m = re.search(r"^concurrency:\s*\n((?:[ \t]+.*\n|\n)+)", texte, re.MULTILINE)
    assert m, "bloc concurrency: absent"
    assert re.search(r"^\s+group:\s*suivi\s*$", m.group(1), re.MULTILINE)
    assert re.search(r"^\s+cancel-in-progress:\s*true\s*$", m.group(1), re.MULTILINE)


def test_detecteur_declencheurs():
    texte = (
        "on:\n  push:\n    branches: [main]\n  workflow_run:\n"
        "    workflows: [\"Valider\"]\n    types: [completed]\njobs:\n"
    )
    assert set(_declencheurs(texte)) == {"push", "workflow_run"}


def test_detecteur_workflows_ecoutes():
    assert _workflows_ecoutes('workflows: ["Valider"]') == ["Valider"]
    assert _workflows_ecoutes("workflows: ['Valider']") == ["Valider"]
    assert _workflows_ecoutes("    workflows:\n      - Valider\n    types: [completed]") == ["Valider"]


def test_detecteur_sans_commentaires():
    texte = "# pull_request_target\non:\n  push:  # pull_request_target\n"
    assert "pull_request_target" not in _sans_commentaires(texte)


# --- valider.yml : les vérifications exigées par la protection de main ---


def _jobs(texte):
    """Bloc `jobs:` -> {id du job: texte du bloc} (clés à 2 espaces)."""
    lignes = texte.splitlines()
    debut = next((i for i, ligne in enumerate(lignes) if re.match(r"^jobs:\s*$", ligne)), None)
    if debut is None:
        return {}
    blocs = {}
    cle = None
    for ligne in lignes[debut + 1:]:
        if ligne.strip() and _indentation(ligne) == 0:
            break
        m = re.match(r"^  ([\w-]+):\s*$", ligne)
        if m:
            cle = m.group(1)
            blocs[cle] = ligne
        elif cle is not None:
            blocs[cle] += "\n" + ligne
    return blocs


def _valider_jobs():
    texte = (RACINE / ".github" / "workflows" / "valider.yml").read_text(encoding="utf-8")
    return _jobs(_sans_commentaires(texte))


def test_valider_garde_les_verifications_requises():
    """Les trois vérifications exigées par la protection de main existent, sous leur id."""
    jobs = _valider_jobs()
    requis = {"traductions", "outils", "sans-donnees-du-jeu"}
    assert requis <= set(jobs), "vérifications requises absentes de valider.yml : " + ", ".join(sorted(requis - set(jobs)))
    avec_nom = [cle for cle in sorted(requis) if re.search(r"^\s{4}name:", jobs[cle], re.MULTILINE)]
    assert not avec_nom, "le nom de la vérification est l'id du job, sans `name:` : " + ", ".join(avec_nom)


def test_outils_resume_la_matrice():
    """`outils` résume le job `tests` (Linux et Windows) et tourne même après un échec."""
    jobs = _valider_jobs()
    assert "outils" in jobs and "tests" in jobs, "jobs outils et tests attendus"
    assert re.search(r"^\s{4}needs:\s*tests\s*$", jobs["outils"], re.MULTILINE), "outils doit dépendre de tests"
    assert re.search(r"^\s{4}if:\s*always\(\)\s*$", jobs["outils"], re.MULTILINE), "outils doit avoir `if: always()`"
    for systeme in ("ubuntu-latest", "windows-latest"):
        assert systeme in jobs["tests"], f"{systeme} absent de la matrice du job tests"


def test_ruff_est_lance():
    """Un job `ruff` lance `ruff check outils tests`."""
    jobs = _valider_jobs()
    assert "ruff" in jobs, "job ruff absent de valider.yml"
    assert "ruff check outils tests" in jobs["ruff"], "« ruff check outils tests » absent du job ruff"


def test_detecteur_jobs():
    texte = _sans_commentaires(
        "name: X\n"
        "jobs:\n"
        "  a:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - run: echo a\n"
        "  # commentaire\n"
        "  b-c:\n"
        "    needs: a\n"
        "    steps:\n"
        "      - run: echo b\n"
        "permissions:\n"
        "  x:\n"
    )
    jobs = _jobs(texte)
    assert list(jobs) == ["a", "b-c"]
    assert "echo a" in jobs["a"] and "echo b" not in jobs["a"]
    assert "needs: a" in jobs["b-c"] and "x:" not in jobs["b-c"]
    assert _jobs("name: X\n") == {}
