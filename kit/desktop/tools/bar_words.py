# SPDX-FileCopyrightText: © 2026 Toparma Ltd
"""The bottom bar's words in other languages: writes the files that KDE reads (gettext .mo).

    python tools/bar_words.py       first drafts made by a computer, not yet checked by a person who speaks the language"""
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QML = ROOT / "config/includes.chroot/usr/share/plasma/plasmoids/org.futureos.apps/contents"
OUT = ROOT / "config/includes.chroot/usr/share/locale"
LANGS = ("es", "fr", "de", "pl", "ar")
PLURAL = {"es": "nplurals=2; plural=n != 1;", "fr": "nplurals=2; plural=n > 1;", "de": "nplurals=2; plural=n != 1;",
          "pl": "nplurals=3; plural=n==1 ? 0 : n%10>=2 && n%10<=4 && (n%100<10 || n%100>=20) ? 1 : 2;",
          "ar": "nplurals=6; plural=n==0 ? 0 : n==1 ? 1 : n==2 ? 2 : n%100>=3 && n%100<=10 ? 3 : n%100>=11 ? 4 : 5;"}
WORDS = """
General¦General¦Général¦Allgemein¦Ogólne¦عام
%1% done. ¦%1 % hecho. ¦%1 % effectué. ¦%1 % fertig. ¦Gotowe w %1%. ¦اكتمل %1%. 
Pinned, not open¦Fijada, sin abrir¦Épinglée, non ouverte¦Angeheftet, nicht geöffnet¦Przypięta, nieotwarta¦مثبّت، غير مفتوح
Open, in front. %1¦Abierta, delante. %1¦Ouverte, au premier plan. %1¦Geöffnet, im Vordergrund. %1¦Otwarta, na wierzchu. %1¦مفتوح، في المقدمة. %1
Open, minimised. %1¦Abierta, minimizada. %1¦Ouverte, réduite. %1¦Geöffnet, minimiert. %1¦Otwarta, zminimalizowana. %1¦مفتوح، مصغّر. %1
Open. %1¦Abierta. %1¦Ouverte. %1¦Geöffnet. %1¦Otwarta. %1¦مفتوح. %1
Pause¦Pausa¦Pause¦Pause¦Wstrzymaj¦إيقاف مؤقت
Play¦Reproducir¦Lecture¦Wiedergabe¦Odtwórz¦تشغيل
Next¦Siguiente¦Suivant¦Weiter¦Następny¦التالي
Previous¦Anterior¦Précédent¦Zurück¦Poprzedni¦السابق
Open new window¦Abrir una ventana nueva¦Ouvrir une nouvelle fenêtre¦Neues Fenster öffnen¦Otwórz nowe okno¦فتح نافذة جديدة
Open¦Abrir¦Ouvrir¦Öffnen¦Otwórz¦فتح
Unpin from the bar¦Quitar de la barra¦Détacher de la barre¦Von der Leiste lösen¦Odepnij od paska¦إلغاء التثبيت من الشريط
Pin to the bar¦Fijar en la barra¦Épingler à la barre¦An die Leiste anheften¦Przypnij do paska¦تثبيت في الشريط
Bring back¦Volver a mostrar¦Réafficher¦Wieder anzeigen¦Przywróć okno¦إظهار من جديد
Minimise¦Minimizar¦Réduire¦Minimieren¦Minimalizuj¦تصغير
Restore size¦Restaurar tamaño¦Rétablir la taille¦Größe wiederherstellen¦Przywróć rozmiar¦استعادة الحجم
Maximise¦Maximizar¦Agrandir¦Maximieren¦Maksymalizuj¦تكبير
Close all windows¦Cerrar todas las ventanas¦Fermer toutes les fenêtres¦Alle Fenster schließen¦Zamknij wszystkie okna¦إغلاق كل النوافذ
Close¦Cerrar¦Fermer¦Schließen¦Zamknij¦إغلاق
99+¦99+¦99+¦99+¦99+¦+99
Close %1¦Cerrar %1¦Fermer %1¦%1 schließen¦Zamknij %1¦إغلاق %1
Show the name under each icon¦Mostrar el nombre debajo de cada icono¦Afficher le nom sous chaque icône¦Namen unter jedem Symbol anzeigen¦Pokazuj nazwę pod każdą ikoną¦إظهار الاسم أسفل كل أيقونة
Apps¦Aplicaciones¦Applications¦Apps¦Aplikacje¦التطبيقات
"""
MANY = {("%1 window", "%1 windows"): ("%1 ventana|%1 ventanas", "%1 fenêtre|%1 fenêtres", "%1 Fenster|%1 Fenster", "%1 okno|%1 okna|%1 okien",
                                      "لا نوافذ|نافذة واحدة|نافذتان|%1 نوافذ|%1 نافذة|%1 نافذة"),
        ("%1 unread. ",) * 2: ("%1 sin leer. |%1 sin leer. ", "%1 non lu. |%1 non lus. ", "%1 ungelesen. |%1 ungelesen. ", "%1 nieprzeczytana. |%1 nieprzeczytane. |%1 nieprzeczytanych. ",
                               "لا شيء غير مقروء. |واحد غير مقروء. |اثنان غير مقروءين. |%1 غير مقروءة. |%1 غير مقروء. |%1 غير مقروء. ")}


def write(path: Path, words: dict[str, str]) -> None:
    rows = sorted((k.encode(), v.encode()) for k, v in words.items())
    ids, texts = b"".join(k + b"\0" for k, _ in rows), b"".join(v + b"\0" for _, v in rows)
    n, a, b = len(rows), [], []
    at_ids = 28 + n * 16
    at_texts, i, t = at_ids + len(ids), 0, 0
    for k, v in rows:
        a += [len(k), at_ids + i]
        b += [len(v), at_texts + t]
        i, t = i + len(k) + 1, t + len(v) + 1
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(struct.pack("<7I", 0x950412DE, 0, n, 28, 28 + n * 8, 0, 28 + n * 16) + struct.pack(f"<{4 * n}I", *a, *b) + ids + texts)


def main() -> None:
    lines = [x.split("¦") for x in WORDS.strip("\n").split("\n")]
    used = {m for f in QML.rglob("*.qml") for m in re.findall(r'i18n\("([^"]*)"', f.read_text(encoding="utf-8"))}
    pairs = {m for f in QML.rglob("*.qml") for m in re.findall(r'i18np\("([^"]*)", "([^"]*)"', f.read_text(encoding="utf-8"))}
    if used != {x[0] for x in lines} or pairs != set(MANY) or any(len(x) != 6 for x in lines):
        sys.exit(f"words of the bar and of this list differ: {used ^ {x[0] for x in lines}} {pairs ^ set(MANY)}")
    for i, lang in enumerate(LANGS):
        words = {"": f"Project-Id-Version: FutureOS New Dawn\nLanguage: {lang}\nMIME-Version: 1.0\nContent-Type: text/plain; charset=UTF-8\n"
                     f"Content-Transfer-Encoding: 8bit\nPlural-Forms: {PLURAL[lang]}\n"}
        words |= {x[0]: x[i + 1] for x in lines}
        for (one, more), t in MANY.items():
            assert t[i].count("|") + 1 == int(PLURAL[lang][9])
            words[f"{one}\0{more}"] = t[i].replace("|", "\0")
        write(OUT / lang / "LC_MESSAGES/plasma_applet_org.futureos.apps.mo", words)
    print(len(lines) + len(MANY), "texts in", len(LANGS), "languages")


if __name__ == "__main__":
    main()
