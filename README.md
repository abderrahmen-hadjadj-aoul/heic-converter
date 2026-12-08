# HEIC Converter

Petit logiciel Windows pour convertir des images **HEIC / HEIF** (photos d'iPhone) en **JPEG**, **PNG** ou **PDF**.
Un seul fichier `.exe`, sans installation, sans Python, et sans l'extension HEVC payante du Microsoft Store.

## Télécharger

Prendre `HeicConverter.exe` dans la page [Releases](../../releases), puis double-cliquer dessus.
Le premier lancement prend quelques secondes (l'exe se décompresse). Windows SmartScreen ou un antivirus peut
signaler un exe non signé : c'est un faux positif courant avec les exe PyInstaller.

## Utilisation

1. **Ajouter des fichiers…** (sélection multiple) ou **Ajouter un dossier…** (case *inclure les sous-dossiers*).
   Seuls les fichiers `.heic`, `.heif` et `.hif` sont pris, quelle que soit la casse.
2. Choisir **un** format sur la ligne *Format* :
   - **JPEG** (qualité réglable, 90 par défaut) ;
   - **PNG** (garde la transparence) ;
   - **PDF** : *un PDF par image* ou *un seul PDF avec toutes les images* (dans l'ordre de la liste, pages au format A4).
3. Sortie : *à côté des originaux* ou dans un *dossier* choisi.
4. **Convertir**, puis **Ouvrir le dossier de sortie**.

Garanties :
- les originaux ne sont **jamais** modifiés ni supprimés ;
- aucun fichier existant n'est écrasé (suffixe `_1`, `_2`… si le nom est pris) ;
- les métadonnées EXIF sont conservées et l'orientation est appliquée ;
- en JPEG/PDF, la transparence est aplatie sur fond blanc ;
- un HEIC contenant plusieurs images (collection, rafale) : *image principale seulement* ou *toutes les images* (`nom_0`, `nom_1`…) ;
- un fichier corrompu est signalé dans le journal sans arrêter le lot ;
- la conversion utilise tous les cœurs du processeur.

### Mode ligne de commande

```bat
HeicConverter.exe --batch DOSSIER_OU_FICHIERS... --format jpeg|png|pdf [--recursive] [--out DOSSIER]
                  [--quality 90] [--all-images] [--pdf-single tout.pdf] --report rapport.txt
```

## Compiler soi-même

Sous Windows, avec Python 3.11+ installé :

```bat
build.bat
```

Le script crée un environnement virtuel, installe `requirements.txt` et produit `dist\HeicConverter.exe`.

## Tests

Les fichiers HEIC d'exemple viennent du dépôt [nokiatech/heif](https://github.com/nokiatech/heif) (branche `gh-pages`,
dossier `content/`) et ne sont pas redistribués ici. Les placer dans `sample_heic/`, puis :

```bat
.venv\Scripts\python tests\creer_dossiers_test.py
.venv\Scripts\python tests\verifier_selection.py dist\HeicConverter.exe
```

`creer_dossiers_test.py` crée des dossiers qui mélangent des HEIC et des fichiers pièges (JPEG, PNG, texte, faux HEIC,
HEIC renommé…). `verifier_selection.py` vérifie que seuls les HEIC sont sélectionnés et convertis, et que les originaux
restent intacts.

## Technique

Python 3.12, [pillow-heif](https://github.com/bigcat88/pillow_heif) (libheif + libde265) pour le décodage,
Pillow pour l'encodage, Tkinter pour l'interface, `ProcessPoolExecutor` pour le parallélisme, PyInstaller `--onefile`.
Le PDF est écrit directement (images JPEG intégrées), sans bibliothèque supplémentaire.

## Licence

Ce projet est distribué sous **GPL-2.0-or-later** (voir `LICENSE`).

L'exe embarque des bibliothèques tierces, dont les licences sont dans [`THIRD_PARTY_LICENSES/`](THIRD_PARTY_LICENSES) :
libheif et libde265 (LGPL-3.0), x265 (GPL-2.0, ce qui impose la GPL pour l'exe), le runtime MinGW-w64,
pillow-heif (BSD-3-Clause), Pillow (MIT-CMU), Python (PSF) et le bootloader PyInstaller (GPL avec exception).
Les liens vers le code source exact de chaque bibliothèque sont dans `THIRD_PARTY_LICENSES/pillow-heif_bundled_libraries.txt`.
