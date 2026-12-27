from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_citation_cff_has_public_identity_and_no_placeholders() -> None:
    text = (REPO_ROOT / "CITATION.cff").read_text(encoding="utf-8")
    assert "Anonymized" not in text
    assert "under review" not in text
    for placeholder in ("REPLACE", "YYYY", "10.xxxx", "anonymous.4open.science"):
        assert placeholder not in text
    cff = yaml.safe_load(text)
    assert cff["cff-version"] == "1.2.0"
    assert cff["version"] == "3.1.0"
    assert cff["date-released"] == "2026-12-27"
    assert cff["license"] == ["MIT", "CC-BY-4.0"]
    assert "doi" not in cff
    assert "10.5281/zenodo." not in text
    author = cff["authors"][0]
    assert author["family-names"] == "Abdelaziz"
    assert author["given-names"] == "Mohamed Ibrahim"
    assert author["affiliation"] == "Independent Researcher"
    assert author["orcid"] == "https://orcid.org/0009-0008-9652-2159"
    assert author["email"] == "melsherbiny0924@gmail.com"
    preferred = cff["preferred-citation"]
    assert preferred["type"] == "article"
    assert preferred["authors"][0]["family-names"] == "Abdelaziz"
    assert cff["repository-code"] == "https://github.com/Mohamed2Elsherbiny/AMX-FL"


def test_manuscript_uses_publisher_neutral_latex_class() -> None:
    manuscript = (REPO_ROOT / "paper" / "manuscript.tex").read_text(
        encoding="utf-8"
    )
    assert r"\documentclass[11pt]{article}" in manuscript
    assert r"\bibliographystyle{plainnat}" in manuscript
    assert r"\journalname" not in manuscript
    assert "svjour3" not in manuscript
    assert "ETR&D" not in manuscript
    assert "10.5281/zenodo." not in manuscript


def test_license_and_provenance_reconcile_identity_and_mixed_licensing() -> None:
    license_text = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "Mohamed Ibrahim Abdelaziz" in license_text
    assert "Independent Researcher" in license_text
    assert "anonymized" not in license_text.lower()
    assert "MIT License" in license_text
    assert "CC-BY-4.0" in license_text
    assert "creativecommons.org/licenses/by/4.0/legalcode" in license_text
    assert "https://github.com/eth-nlped/mathdial" in license_text

    provenance = (REPO_ROOT / "DATA_PROVENANCE.md").read_text(encoding="utf-8")
    assert "Macina" in provenance
    assert "https://github.com/eth-nlped/mathdial" in provenance
    assert "CC BY 4.0" in provenance
    assert "Maurya" in provenance
    assert "benchmarks/v2" in provenance
    assert "synthetic" in provenance.lower()
    assert "stipulated" in provenance.lower()
    assert "No human-subjects data" in provenance


def test_codemeta_is_public_valid_and_placeholder_free() -> None:
    text = (REPO_ROOT / "codemeta.json").read_text(encoding="utf-8")
    for placeholder in ("REPLACE", "YYYY", "10.xxxx", "under review"):
        assert placeholder not in text
    meta = json.loads(text)
    assert meta["@type"] == "SoftwareSourceCode"
    assert meta["version"] == "3.1.0"
    assert meta["datePublished"] == "2026-12-27"
    assert "https://spdx.org/licenses/MIT.html" in meta["license"]
    assert "https://creativecommons.org/licenses/by/4.0/" in meta["license"]
    author = meta["author"][0]
    assert author["givenName"] == "Mohamed Ibrahim"
    assert author["familyName"] == "Abdelaziz"
    assert author["affiliation"]["name"] == "Independent Researcher"
    assert author["@id"] == "https://orcid.org/0009-0008-9652-2159"
    assert meta["referencePublication"]["creativeWorkStatus"].startswith(
        "manuscript"
    )
    assert meta["codeRepository"] == "https://github.com/Mohamed2Elsherbiny/AMX-FL"
    assert "identifier" not in meta
    assert "10.5281/zenodo." not in text

    zenodo_text = (REPO_ROOT / ".zenodo.json").read_text(encoding="utf-8")
    for placeholder in ("REPLACE", "YYYY", "10.xxxx", "under review"):
        assert placeholder not in zenodo_text
    zenodo = json.loads(zenodo_text)
    assert zenodo["version"] == "3.1.0"
    assert zenodo["publication_date"] == "2026-12-27"
    assert zenodo["license"] == "MIT"
    assert zenodo["creators"][0]["name"] == "Abdelaziz, Mohamed Ibrahim"
    assert zenodo["creators"][0]["orcid"] == "0009-0008-9652-2159"
    assert "CC BY 4.0" in zenodo["notes"]
    assert "10.5281/zenodo." not in zenodo_text


def test_readme_matches_v2_results_and_public_release_status() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    normalized_readme = " ".join(readme.split())
    assert "Anonymized for review" not in readme
    assert "under review" not in readme
    assert "Mohamed Ibrahim Abdelaziz" in readme
    assert "Independent Researcher" in readme
    assert "`article`" in normalized_readme
    assert "not formatted for a" in normalized_readme
    assert "specific journal or conference" in normalized_readme
    for stale in ("9.8%", "85.4%", "79.6%", "κ = 0.49"):
        assert stale not in readme
    for expected in (
        "benchmarks/v2",
        "78.99%",
        "96.65%",
        "0.6261",
        "0.9204",
        "24 of 2,016",
        "1.19%",
        "n=40",
        "n=41",
        "n=5",
    ):
        assert expected in readme, expected
    assert "Equity" in readme
    assert "not human-subject evidence" in readme
    assert "WebXRGateway" in readme
    assert "LearnerDataGovernor" in readme
    assert "DATA_PROVENANCE.md" in readme
    assert "CITATION.cff" in readme
    assert "Release" in readme or "release" in readme
    assert re.search(r"M4", readme)
    assert re.search(r"M5", readme)
    assert "DOI" in readme
    assert "10.5281/zenodo." not in readme


def test_implementation_records_exist_for_m4_and_m5() -> None:
    m4 = (REPO_ROOT / "docs" / "m4" / "IMPLEMENTATION.md").read_text(
        encoding="utf-8"
    )
    m5 = (REPO_ROOT / "docs" / "m5" / "IMPLEMENTATION.md").read_text(
        encoding="utf-8"
    )
    for term in (
        "statistics.py",
        "equity_v2.py",
        "benchmark_v2.py",
        "benchmarks/v2",
        "missing",
    ):
        assert term in m4
    for term in (
        "governance",
        "WebXRGateway",
        "TokenAuthenticator",
        "consent",
        "retention",
        "CITATION.cff",
        "LICENSE",
    ):
        assert term in m5


def test_v3_rejudge_is_disclosed_and_no_secret_is_committed() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    for expected in (
        "benchmarks/v3",
        "--version 3",
        "79.89%",
        "0 of 2,016",
        "0.623",
        "0.9044",
        "max_tokens=4096",
        "seed=0",
        "strictly deterministic",
        "raw_judge_responses_v3.json",
        "PROVENANCE.md",
    ):
        assert expected in readme, expected

    provenance = (REPO_ROOT / "DATA_PROVENANCE.md").read_text(encoding="utf-8")
    assert "benchmarks/v3" in provenance
    assert "2026-12-17" in provenance
    assert "no api key" in " ".join(provenance.lower().split())
    assert "--version 3" in provenance

    m4 = (REPO_ROOT / "docs" / "m4" / "IMPLEMENTATION.md").read_text(
        encoding="utf-8"
    )
    assert "rejudge_v3.py" in m4
    assert "benchmark_v3.py" in m4
    assert "133 passed" in m4

    v3_readme = (REPO_ROOT / "benchmarks" / "v3" / "README.md").read_text(
        encoding="utf-8"
    )
    assert "--version 3" in v3_readme
    assert "no secrets" in v3_readme.lower()

    for relative in (
        "README.md",
        "DATA_PROVENANCE.md",
        "docs/m4/IMPLEMENTATION.md",
        "benchmarks/v3/rejudge/raw_judge_responses_v3.json",
        "benchmarks/v3/rejudge/PROVENANCE.md",
        "benchmarks/v3/results/stats_summary_v3.json",
        "src/amxfl/evaluation/rejudge_v3.py",
        "src/amxfl/evaluation/benchmark_v3.py",
    ):
        text = (REPO_ROOT / relative).read_text(encoding="utf-8")
        assert not re.search(r"gsk_[A-Za-z0-9]{16,}", text), relative
