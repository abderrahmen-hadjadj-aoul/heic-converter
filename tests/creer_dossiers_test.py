"""Crée tests/dossiers/ : des dossiers mêlant des HEIC et d'autres fichiers,
pour vérifier que le programme ne sélectionne QUE les HEIC/HEIF.

Usage : python tests/creer_dossiers_test.py
Le fichier tests/dossiers/attendu.json décrit ce qui doit être sélectionné.
"""
import json
import shutil
from pathlib import Path

from PIL import Image
import pillow_heif

pillow_heif.register_heif_opener()

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "sample_heic"
BASE = ROOT / "tests" / "dossiers"


def heic(dst: Path, sample: str = "spring_1440x960.heic") -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SAMPLES / sample, dst)


def jpg(dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 48), (30, 120, 200)).save(dst, "JPEG")


def png(dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", (64, 48), (200, 30, 30, 128)).save(dst, "PNG")


def text(dst: Path, content: str = "fichier de test\n") -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(content, encoding="utf-8")


def raw(dst: Path, data: bytes) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(data)


def main() -> None:
    if BASE.exists():
        shutil.rmtree(BASE)

    # 01 : uniquement des HEIC
    d = BASE / "01_heic_seulement"
    heic(d / "autumn.heic", "autumn_1440x960.heic")
    heic(d / "winter.heic", "winter_1440x960.heic")
    heic(d / "summer.heic", "summer_1440x960.heic")

    # 02 : HEIC mélangés à d'autres types
    d = BASE / "02_mixte"
    heic(d / "vacances_01.heic", "autumn_1440x960.heic")
    heic(d / "vacances_02.heic", "spring_1440x960.heic")
    jpg(d / "photo.jpg")
    png(d / "capture.png")
    text(d / "notes.txt")
    raw(d / "document.pdf", b"%PDF-1.4\n%%EOF\n")
    raw(d / "video.mp4", b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
    raw(d / "archive.zip", b"PK\x05\x06" + b"\x00" * 18)
    jpg(d / "photo.heic.jpg")       # contient « .heic » mais c'est un JPEG
    text(d / "heic_liste.txt")      # « heic » dans le nom, pas l'extension

    # 03 : extensions en majuscules / variantes
    d = BASE / "03_majuscules"
    heic(d / "IMG_0001.HEIC")
    heic(d / "IMG_0002.Heic")
    heic(d / "image.HEIF")
    heic(d / "image2.heif")
    jpg(d / "IMG_0003.JPG")
    png(d / "IMG_0004.PNG")

    # 04 : sous-dossiers (dépend de « inclure les sous-dossiers »)
    d = BASE / "04_sous_dossiers"
    heic(d / "racine.heic")
    text(d / "lisez-moi.txt")
    heic(d / "niveau_a" / "a.heic")
    jpg(d / "niveau_a" / "a.jpg")
    heic(d / "niveau_a" / "niveau_b" / "b.heic", "big_tree.heic")
    png(d / "niveau_a" / "niveau_b" / "b.png")
    text(d / "dossier_piege.heic" / "contenu.txt")  # un DOSSIER nommé .heic

    # 05 : aucun HEIC
    d = BASE / "05_aucun_heic"
    jpg(d / "a.jpg")
    png(d / "b.png")
    text(d / "c.txt")

    # 06 : pièges sur le contenu
    d = BASE / "06_pieges"
    heic(d / "vrai.heic")
    text(d / "faux.heic", "je ne suis pas une image\n")   # extension HEIC, contenu texte
    heic(d / "heic_deguise.jpg")                         # contenu HEIC, extension .jpg
    heic(d / "heic_sans_extension")                      # contenu HEIC, pas d'extension
    raw(d / "vide.heic", b"")                            # fichier vide

    expected = {
        # dossier : (sélection sans sous-dossiers, sélection avec sous-dossiers, fichiers en erreur)
        "01_heic_seulement": [["autumn.heic", "summer.heic", "winter.heic"], None, []],
        "02_mixte": [["vacances_01.heic", "vacances_02.heic"], None, []],
        "03_majuscules": [["IMG_0001.HEIC", "IMG_0002.Heic", "image.HEIF", "image2.heif"], None, []],
        "04_sous_dossiers": [["racine.heic"],
                             ["niveau_a/a.heic", "niveau_a/niveau_b/b.heic", "racine.heic"], []],
        "05_aucun_heic": [[], None, []],
        "06_pieges": [["faux.heic", "vide.heic", "vrai.heic"], None, ["faux.heic", "vide.heic"]],
    }
    for v in expected.values():
        if v[1] is None:
            v[1] = v[0]
    (BASE / "attendu.json").write_text(json.dumps(expected, indent=2, ensure_ascii=False),
                                       encoding="utf-8")

    total = sum(1 for p in BASE.rglob("*") if p.is_file()) - 1
    print(f"{BASE} : {total} fichiers de test créés dans {len(expected)} dossiers.")


if __name__ == "__main__":
    main()
