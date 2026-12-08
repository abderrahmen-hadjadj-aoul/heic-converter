"""Vérifie, sur tests/dossiers/, que seuls les HEIC/HEIF sont sélectionnés et
convertis, que les fichiers piégés finissent en erreur propre, et que les
originaux ne sont jamais modifiés.

Usage :
  python tests/verifier_selection.py                       # teste src/heic_converter.py
  python tests/verifier_selection.py dist/HeicConverter.exe  # teste l'exe compilé
"""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "tests" / "dossiers"


def snapshot(folder: Path) -> dict[str, str]:
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def run(cmd: list[str], args: list[str], report: Path) -> list[str]:
    subprocess.run(cmd + args + ["--report", str(report)], check=False, timeout=600)
    return report.read_text(encoding="utf-8").splitlines()


def main() -> int:
    exe = sys.argv[1] if len(sys.argv) > 1 else None
    cmd = [str(Path(exe).resolve())] if exe else [sys.executable, str(ROOT / "src" / "heic_converter.py")]
    expected = json.loads((BASE / "attendu.json").read_text(encoding="utf-8"))
    before = snapshot(BASE)
    work = Path(tempfile.mkdtemp(prefix="verif_heic_"))
    problems: list[str] = []
    print(f"Programme testé : {' '.join(cmd)}\n")

    for name, (flat, recursive, in_error) in expected.items():
        folder = BASE / name
        for rec, want in ((False, flat), (True, recursive)):
            out = work / f"{name}_{'rec' if rec else 'flat'}"
            lines = run(cmd, ["--batch", str(folder), "--format", "jpeg", "--out", str(out)]
                        + (["--recursive"] if rec else []), work / "rapport.txt")
            selected = sorted(str(Path(l.strip()).relative_to(folder)).replace("\\", "/")
                              for l in lines if l.startswith("  "))
            errors = sorted(Path(l.split(" :: ")[0][len("ERREUR "):]).name
                            for l in lines if l.startswith("ERREUR "))
            produced = sorted(p.name for p in out.glob("*")) if out.exists() else []
            ok_count = len(want) - len(in_error)
            status = "OK " if (selected == sorted(want) and errors == sorted(in_error)
                               and len(produced) == ok_count
                               and all(p.endswith(".jpg") for p in produced)) else "ECHEC"
            if status != "OK ":
                problems.append(f"{name} rec={rec}: sélection={selected} attendu={want} "
                                f"erreurs={errors} produits={produced}")
            print(f"[{status}] {name:20} {'avec' if rec else 'sans'} sous-dossiers : "
                  f"{len(selected)} sélectionné(s), {len(produced)} JPEG, {len(errors)} erreur(s)"
                  + (f" -> {', '.join(errors)}" if errors else ""))

    # Tout le dossier d'un coup, en un seul PDF
    pdf = work / "tout.pdf"
    lines = run(cmd, ["--batch", str(BASE), "--recursive", "--format", "pdf",
                      "--pdf-single", str(pdf)], work / "rapport.txt")
    total = sum(len(v[1]) for v in expected.values())
    total_err = sum(len(v[2]) for v in expected.values())
    pdf_line = next((l for l in lines if l.startswith("PDF ")), "PDF absent")
    fin = next((l for l in lines if l.startswith("FIN ")), "")
    print(f"\nTout le dossier -> un seul PDF : {fin} | {pdf_line}")
    if f"fichiers={total} erreurs={total_err}" not in fin or not pdf.exists():
        problems.append(f"PDF unique : {fin} {pdf_line} (attendu fichiers={total} erreurs={total_err})")

    after = snapshot(BASE)
    if before != after:
        problems.append("des fichiers de tests/dossiers ont été modifiés ou ajoutés !")
    print("Originaux intacts :", "oui" if before == after else "NON")

    shutil.rmtree(work, ignore_errors=True)
    print("\nRESULTAT :", "TOUT OK" if not problems else "\n  " + "\n  ".join(problems))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
