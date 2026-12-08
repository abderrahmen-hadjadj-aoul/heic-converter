# Convertisseur HEIC → JPEG / PNG / PDF (Windows)

## Objectif
Un petit logiciel Windows **avec interface graphique (GUI)** très simple pour convertir des images **HEIC/HEIF** en **JPEG**, **PNG** ou **PDF**.

- Livrable : **un seul fichier `.exe`**, sans installation, qu'on ouvre directement.
- Priorité : **rapide et efficace** (conversion en lot, parallélisée).
- L'utilisateur peut :
  1. sélectionner **plusieurs fichiers** à la main, **ou**
  2. sélectionner **un dossier** (option : inclure les sous-dossiers).
- Le programme génère de **nouvelles images** dans le format choisi. Les originaux ne sont **jamais modifiés ni supprimés**.

## Stack technique retenue
| Élément | Choix | Pourquoi |
|---|---|---|
| Langage | **Python 3.11+** | Simple ; le coût réel de la conversion est dans le code C (décodage HEVC, encodage JPEG/PNG) |
| Décodage HEIC | **pillow-heif** (+ **Pillow**) | Embarque libheif + libde265 précompilés pour Windows. Ne PAS dépendre de WIC / de l'extension HEVC du Microsoft Store (souvent payante, absente par défaut) |
| GUI | **Tkinter** (inclus dans Python), éventuellement **CustomTkinter** pour un rendu moderne | Léger, sans dépendance lourde |
| Parallélisme | `concurrent.futures.ProcessPoolExecutor` (1 worker par cœur CPU) | Gain d'environ ×6 à ×8 sur un CPU 8 cœurs |
| Packaging | **PyInstaller `--onefile --windowed`** | Un seul `.exe` (~25-35 Mo) |

Alternatives écartées : C#/.NET + Magick.NET (exe trop lourd), Rust + egui + libheif (liaison statique de libheif pénible sous Windows pour un gain de vitesse quasi nul), Go + Fyne (cgo + compilation croisée compliqués).

## Fonctionnalités attendues
- Boutons **« Ajouter des fichiers »** (sélection multiple, filtre `*.heic;*.heif`) et **« Ajouter un dossier »** (+ case « inclure les sous-dossiers »).
- Liste des fichiers en attente, avec la possibilité de vider la liste ou d'en retirer des fichiers.
- Choix du format : **JPEG**, **PNG** ou **PDF** (PDF : **un PDF par image** ou **un seul PDF avec toutes les images**, dans l'ordre de la liste ; pages ajustées au format A4 ; images intégrées en JPEG, la qualité JPEG s'applique ; PDF écrit sans dépendance supplémentaire).
- Mode sans interface pour les tests : `HeicConverter.exe --batch DOSSIER --format jpeg|png|pdf [--recursive] [--out DIR] [--all-images] [--pdf-single F.pdf] --report rapport.txt`.
- Tests : `tests/creer_dossiers_test.py` (dossiers mêlant HEIC et autres fichiers) puis `tests/verifier_selection.py [dist/HeicConverter.exe]`.
- **Qualité JPEG** réglable par un curseur (90 par défaut).
- Dossier de sortie : **à côté des originaux** (par défaut) ou **dossier choisi**.
- **Ne jamais écraser** un fichier existant : ajouter un suffixe `_1`, `_2`…
- Conserver les **métadonnées EXIF** et appliquer l'**orientation** correctement.
- **Transparence (alpha)** : conservée en PNG ; en JPEG, l'image est aplatie sur fond blanc.
- **HEIC contenant plusieurs images** (collections, rafales) : option « image principale seulement » (par défaut) ou « toutes les images » → `nom_0.jpg`, `nom_1.jpg`…
- **Barre de progression**, compteur (X / N), **journal des erreurs** (un fichier corrompu ne doit pas arrêter le lot).
- L'interface reste **réactive** pendant la conversion (travail hors du thread de l'interface ; mises à jour via `root.after` / une file d'attente).
- Bouton **« Ouvrir le dossier de sortie »** à la fin.

## Points d'attention techniques
- Avec PyInstaller + multiprocessing sous Windows : appeler **`multiprocessing.freeze_support()`** dans `if __name__ == "__main__":`, sinon l'exe se relance en boucle.
- Appeler `pillow_heif.register_heif_opener()` **dans chaque processus worker** (fonction `initializer`).
- PyInstaller ne fait **pas** de compilation croisée : le `.exe` doit être compilé **sous Windows**.
- Vérifier que les DLL de pillow-heif sont bien embarquées (sinon : `--collect-all pillow_heif`).
- Le premier lancement d'un exe `--onefile` prend ~1-2 s (décompression), c'est normal. Certains antivirus le signalent parfois par erreur.
- Licences : le paquet binaire pillow-heif embarque **x265 (GPLv2)**, lié directement par libheif.dll (non retirable sans recompiler libheif). L'exe est donc distribué sous GPL : le projet est sous **GPL-2.0-or-later**, et les licences tierces sont dans `THIRD_PARTY_LICENSES/`.
- Orientation : pillow-heif applique déjà la rotation (irot/imir) et remet le tag EXIF Orientation à 1 → ne pas appeler `ImageOps.exif_transpose` (double rotation). `_clean_exif` force Orientation=1.
- `ttk.Progressbar.step()` revient à 0 en atteignant le maximum : utiliser `configure(value=...)`.

## Arborescence
```
HEIC Converter/
├── CLAUDE.md
├── README.md
├── LICENSE                 # GPL-2.0 (ajoutée par GitHub)
├── THIRD_PARTY_LICENSES/   # licences des bibliothèques embarquées dans l'exe
├── src/heic_converter.py   # GUI + conversion + mode --batch
├── requirements.txt        # versions figées
├── build.bat               # venv + dépendances + PyInstaller
├── tests/                  # creer_dossiers_test.py, verifier_selection.py
├── sample_heic/            # (non versionné) fichiers Nokia HEIF
└── dist/                   # (non versionné) HeicConverter.exe, publié en release GitHub
```

## Déjà fait
Le dossier **`sample_heic/`** contient 9 fichiers de test du projet de référence Nokia HEIF
(https://github.com/nokiatech/heif, branche `gh-pages`, dossier `content/`).
Tous les en-têtes ont été vérifiés (`ftyp` valide).

| Fichier | Taille | Particularité |
|---|---|---|
| autumn_1440x960.heic | 294 Ko | Photo simple |
| winter_1440x960.heic | 248 Ko | Photo simple |
| spring_1440x960.heic | 52 Ko | Photo simple, très compressée |
| summer_1440x960.heic | 201 Ko | Photo simple |
| big_tree.heic | 1,3 Mo | Grande photo, haute qualité |
| alpha_1440x960.heic | 443 Ko | **Transparence** (canal alpha) → tester PNG vs JPEG |
| season_collection_1440x960.heic | 793 Ko | **Plusieurs images** dans un fichier |
| bird_burst.heic | 470 Ko | **Rafale** (séquence d'images, marque `msf1`) |
| starfield_animation.heic | 381 Ko | **Animation** (séquence, marque `msf1`) |

Les fichiers `msf1` (séquences) peuvent ne pas être pris en charge comme images fixes par pillow-heif.
Il faut les gérer proprement : extraire ce qui est possible, ou bien inscrire une erreur claire dans le journal, sans planter.

## État
Fait : application, build, tests sans interface, tests de sélection sur l'exe, test de vrais clics sur l'exe
(dialogues Windows, ajout fichiers/dossier, doublons, retrait, options, JPEG, PDF unique, anti-écrasement, ouverture du dossier).
Les `msf1` donnent : rafale → 4 images ; animation → seulement l'image fixe.

Reste à faire : vérifier l'exe sur une machine **sans** Python ni extension HEVC ; tester une vraie photo HEIC d'iPhone (EXIF réel).
