#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 entrosana
"""MCP-Server für lp21.py — der Lehrplan 21 als Werkzeug für Sprachmodelle.

Herausgeber: entrosana · https://github.com/entrosana/tools
Lizenz: AGPL-3.0-or-later, siehe LICENSE.

Warum es diesen Server gibt: lp21.py liefert Kompetenzcode, Wortlaut und
belastbare Quellenangabe. Gebraucht wird das mitten im Schreiben, nicht davor.
Über die Kommandozeile muss ein Mensch aufrufen und einfügen; über MCP holt
sich das Modell die Stelle selbst, während es plant, formuliert oder prüft.

Bauform: Wie lp21.py kommt auch dieser Server mit der Standardbibliothek aus.
Kein SDK, keine Installation, kein virtuelles Umfeld — die Datei genügt. Das
Protokoll ist JSON-RPC 2.0 über stdin/stdout, zeilenweise.

Wichtig für die Wartung: stdout gehört dem Protokoll. lp21.py schreibt seine
Ergebnisse aber mit print(). Jeder Aufruf läuft deshalb unter
contextlib.redirect_stdout; ohne das würde die erste Ausgabe den Datenstrom
zerstören. Meldungen dieses Servers gehen nach stderr.

Zu den Inhalten: Dieser Server liefert keinen Lehrplantext mit. Er liest den
Index, den lp21.py auf dem eigenen Rechner aufgebaut hat. Die Rechte an den
Inhalten liegen bei der Erziehungsdirektion des Kantons Bern beziehungsweise
der D-EDK.
"""

import contextlib
import io
import json
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lp21  # noqa: E402  — erst nach dem Pfad, absichtlich

SERVER_NAME = 'lp21'
SERVER_VERSION = '1.3.1'

# Neueste zuerst. Fragt die Gegenstelle eine Fassung an, die hier steht, wird
# genau diese bestätigt; sonst die neueste, die dieser Server beherrscht.
UNTERSTUETZTE_FASSUNGEN = ('2025-06-18', '2025-03-26', '2024-11-05')


def melde(text):
    """Nach stderr, niemals nach stdout — dort läuft das Protokoll."""
    sys.stderr.write('[lp21-mcp] %s\n' % text)
    sys.stderr.flush()


# ------------------------------------------------------------- Werkzeuge

# «export» fehlt hier bewusst: der Befehl schreibt den gesamten Bestand als
# Markdown auf die Platte. Das ist eine Massenausleitung fremdrechtlich
# gebundener Inhalte und gehört in eine bewusste Handbewegung auf der
# Kommandozeile, nicht in ein Werkzeug, das ein Modell nebenbei auslösen kann.
WERKZEUGE = [
    {
        'name': 'lp21_status',
        'description': (
            'Prüft, ob der Lehrplan-Index auf diesem Rechner vorhanden und '
            'vollständig ist. Ohne Index arbeitet nur lp21_index. Immer '
            'zuerst aufrufen, wenn ein anderer Aufruf «Index fehlt» meldet.'),
        'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
        'befehl': 'status',
        'baue': lambda a: [],
    },
    {
        'name': 'lp21_index',
        'description': (
            'Baut den Index einmalig auf, indem be.lehrplan.ch abgerufen wird. '
            'Läuft rund acht Minuten: etwa 474 Seiten mit 0,4 s Abstand. '
            'ACHTUNG: «praefix» macht den Lauf NICHT kürzer. Der Kompetenzcode '
            'steht nicht in der Seitenadresse, sondern erst auf der Seite — '
            'gefiltert wird deshalb erst nach dem Abruf. Ein Präfix begrenzt '
            'nur, was gespeichert wird, und erspart der Quelle keinen einzigen '
            'Abruf. Braucht als einziges Werkzeug eine Netzverbindung. Wegen '
            'der Laufzeit gehört der erste Aufbau auf die Kommandozeile, nicht '
            'hierher.'),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'praefix': {
                    'type': 'array', 'items': {'type': 'string'},
                    'description': ('Fachbereichskürzel, auf die der gespeicherte '
                                    'Index eingeschränkt wird. Leer = alles. Spart '
                                    'KEINE Abrufe und keine Zeit.')},
                'frisch': {
                    'type': 'boolean',
                    'description': 'Zwischenspeicher umgehen und neu abrufen.'},
            },
            'additionalProperties': False,
        },
        'befehl': 'index',
        'baue': lambda a: list(a.get('praefix') or []) + (['--frisch'] if a.get('frisch') else []),
    },
    {
        'name': 'lp21_zeige',
        'description': (
            'Gibt eine Kompetenz vollständig aus: Titel, Pfad im Lehrplan, '
            'Handlungsaspekt, alle Kompetenzstufen mit Zyklus und Wortlaut, '
            'verbindliche Inhalte, Querverweise und den stabilen Permalink. '
            'Das ist der Befehl für «was steht da genau».'),
        'inputSchema': {
            'type': 'object',
            'properties': {'code': {
                'type': 'string',
                'description': 'Kompetenzcode, z. B. ERG.5.6 oder MA.1.A.3'}},
            'required': ['code'], 'additionalProperties': False,
        },
        'befehl': 'zeige',
        'baue': lambda a: [a['code']],
    },
    {
        'name': 'lp21_zitat',
        'description': (
            'Liefert die fertige Quellenangabe zu einer Kompetenz oder einer '
            'einzelnen Kompetenzstufe, nach der amtlichen Zitierhilfe, samt '
            'Permalink. Immer dieses Werkzeug verwenden, wenn eine Fundstelle '
            'belegt werden soll — die Angabe niemals selbst formulieren.'),
        'inputSchema': {
            'type': 'object',
            'properties': {'code': {
                'type': 'string',
                'description': 'Code, wahlweise mit Stufe: ERG.5.6 oder ERG.5.6.d'}},
            'required': ['code'], 'additionalProperties': False,
        },
        'befehl': 'zitat',
        'baue': lambda a: [a['code']],
    },
    {
        'name': 'lp21_suche',
        'description': (
            'Volltextsuche NUR im Wortlaut von Kompetenztiteln, '
            'Kompetenzstufen und überfachlichen Kompetenzen, z. B. '
            '«Konflikt» oder «Hörtexte». Ungeeignet für Fachnamen, '
            'Zyklusangaben und Kompetenzbereiche — die stehen in der '
            'Gliederung, nicht im Text, und werden deshalb nicht '
            'gefunden. Für «alles zu einem Fach» lp21_baum benutzen.'),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'seite': {
                    'type': 'integer', 'minimum': 1,
                    'description': ('Seite der Ausgabe, ab 1. Lange Ausgaben werden '
                                    'geteilt; die Fusszeile nennt die nächste Seite.')},
                'text': {
                'type': 'string', 'description': 'Suchbegriff, z. B. Konflikt'}},
            'required': ['text'], 'additionalProperties': False,
        },
        'befehl': 'suche',
        'baue': lambda a: [a['text']],
    },
    {
        'name': 'lp21_baum',
        'description': (
            'Der Einstieg für «alles zu einem Fach»: Gliederung nach '
            'Fachbereich und Kompetenzbereich, mit Codes. Ohne Angabe die '
            'oberste Ebene, mit Präfix der Ausschnitt darunter — D für '
            'Deutsch, MA für Mathematik, NMG für Natur, Mensch, '
            'Gesellschaft. Danach mit lp21_zeige eine Kompetenz vertiefen.'),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'seite': {
                    'type': 'integer', 'minimum': 1,
                    'description': ('Seite der Ausgabe, ab 1. Lange Ausgaben werden '
                                    'geteilt; die Fusszeile nennt die nächste Seite.')},
                'praefix': {
                'type': 'string',
                'description': 'Fachbereich oder Ausschnitt, z. B. D, MA oder MA.1. Leer = oberste Ebene.'}},
            'additionalProperties': False,
        },
        'befehl': 'baum',
        'baue': lambda a: [a['praefix']] if a.get('praefix') else [],
    },
    {
        'name': 'lp21_ueberfachlich',
        'description': (
            'Die überfachlichen Kompetenzen, die im Lehrplan keinen Code '
            'tragen — personale, soziale und methodische. Ohne Angabe alle, '
            'mit Text gefiltert.'),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'seite': {
                    'type': 'integer', 'minimum': 1,
                    'description': ('Seite der Ausgabe, ab 1. Lange Ausgaben werden '
                                    'geteilt; die Fusszeile nennt die nächste Seite.')},
                'text': {
                'type': 'string', 'description': 'Filterbegriff. Leer = alle Gruppen.'}},
            'additionalProperties': False,
        },
        'befehl': 'ueberfachlich',
        'baue': lambda a: [a['text']] if a.get('text') else [],
    },
    {
        'name': 'lp21_pruefe',
        'description': (
            'Prüft eine .docx- oder .md-Datei: schlägt jeden darin genannten '
            'Kompetenzcode nach und vergleicht jedes «…»-Zitat ab 12 Zeichen mit '
            'dem Wortlaut im Lehrplan. Meldet erfundene Codes und abweichende '
            'Zitate. Der Befehl, mit dem sich eine Behauptung belegen lässt, '
            'statt sie zu glauben.'),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'seite': {
                    'type': 'integer', 'minimum': 1,
                    'description': ('Seite der Ausgabe, ab 1. Lange Ausgaben werden '
                                    'geteilt; die Fusszeile nennt die nächste Seite.')},
                'datei': {
                'type': 'string',
                'description': 'Pfad zur .docx- oder .md-Datei auf diesem Rechner'}},
            'required': ['datei'], 'additionalProperties': False,
        },
        'befehl': 'pruefe',
        'baue': lambda a: [a['datei']],
    },
]

NACH_NAME = dict((w['name'], w) for w in WERKZEUGE)


def werkzeugliste():
    """Die Liste für tools/list — ohne die internen Felder."""
    return [{'name': w['name'], 'description': w['description'],
             'inputSchema': w['inputSchema']} for w in WERKZEUGE]


class Abgelehnt(Exception):
    """Eingabe ausserhalb dessen, was der Server einem Modell erlaubt."""


def pruefe_wurzeln():
    """Verzeichnisse, aus denen lp21_pruefe lesen darf.

    LP21_WURZELN (mit os.pathsep getrennt) legt sie fest. Ohne Angabe gilt
    das Arbeitsverzeichnis, in dem die Gegenstelle den Server gestartet hat,
    also in der Regel das Projekt. Ist das die Wurzel des Dateisystems, wird
    nichts freigegeben: dann muss LP21_WURZELN gesetzt werden.
    """
    roh = os.environ.get('LP21_WURZELN', '')
    wurzeln = [w for w in roh.split(os.pathsep) if w.strip()] or [os.getcwd()]
    echt = []
    for w in wurzeln:
        r = os.path.realpath(os.path.expanduser(w))
        if r != os.path.realpath(os.sep):
            echt.append(r)
    return echt


def erlaubter_pfad(datei):
    """Prüft einen Pfad aus lp21_pruefe und gibt seinen echten Pfad zurück.

    Ein Modell kann diesen Pfad aus einer eingeschleusten Anweisung haben.
    Deshalb: Symlinks auflösen, nur innerhalb der Wurzeln, keine verborgenen
    Verzeichnisse oder Dateien (.ssh, .config, Notizablagen), nur gewöhnliche
    Dateien der unterstützten Formate. Grösse prüft lp21 selbst.
    """
    if not isinstance(datei, str) or '\x00' in datei:
        raise Abgelehnt('«datei» muss ein Pfad als Text sein.')
    wurzeln = pruefe_wurzeln()
    if not wurzeln:
        raise Abgelehnt('Keine Leseverzeichnisse freigegeben. LP21_WURZELN '
                        'auf das Verzeichnis mit den Planungen setzen.')
    basis = wurzeln[0]
    echt = os.path.realpath(os.path.join(basis, os.path.expanduser(datei)))
    for w in wurzeln:
        try:
            innen = os.path.commonpath([echt, w]) == w
        except ValueError:
            innen = False
        if innen:
            teile = os.path.relpath(echt, w).split(os.sep)
            if any(t.startswith('.') for t in teile):
                raise Abgelehnt('Verborgene Dateien und Verzeichnisse werden '
                                'nicht gelesen: %s' % datei)
            if not echt.lower().endswith(lp21.PRUEFE_ENDUNGEN):
                raise Abgelehnt('Nicht unterstütztes Format: %s. Geprüft werden %s.'
                                % (os.path.basename(echt), ', '.join(lp21.PRUEFE_ENDUNGEN)))
            if not os.path.isfile(echt):
                raise Abgelehnt('Keine vorhandene gewöhnliche Datei: %s' % datei)
            return echt
    raise Abgelehnt('%s liegt ausserhalb der freigegebenen Verzeichnisse (%s). '
                    'Freigabe über LP21_WURZELN.' % (datei, os.pathsep.join(wurzeln)))


class UnbekanntesWerkzeug(Exception):
    """Der Name aus tools/call steht nicht in WERKZEUGE."""


class FehlendesFeld(Exception):
    """Ein als required deklariertes Feld fehlt im Aufruf.

    Bewusst eine eigene Klasse: früher fiel das mit dem KeyError des
    Argumentaufbaus zusammen und wurde als «Methode nicht gefunden»
    beantwortet. Das Modell konnte daraus nicht lernen, was zu tun ist.
    """


def rufe_werkzeug(name, args):
    """Führt einen lp21-Befehl aus und gibt seine Ausgabe als Text zurück.

    Der Kern schreibt mit print(). Weil stdout hier dem Protokoll gehört, wird
    er für die Dauer des Aufrufs umgeleitet. Der Rückgabewert des Befehls
    entscheidet, ob das Ergebnis als Fehler gilt: lp21 nutzt 0 für Erfolg.
    """
    w = NACH_NAME.get(name)
    if w is None:
        raise UnbekanntesWerkzeug(
            'Es gibt kein Werkzeug «%s». Vorhanden sind: %s.'
            % (name, ', '.join(sorted(NACH_NAME))))

    args = args or {}
    if not isinstance(args, dict):
        raise Abgelehnt('«arguments» muss ein Objekt sein.')
    fehlt = [f for f in w['inputSchema'].get('required', []) if not args.get(f)]
    if fehlt:
        raise FehlendesFeld(
            'Dem Aufruf von %s fehlt: %s. Erwartet werden: %s.'
            % (name, ', '.join(fehlt),
               ', '.join(sorted(w['inputSchema'].get('properties', {}))) or '—'))

    pruefe_argumente(w, args)
    seite = args.pop('seite', 1) if 'seite' in args else 1

    if w['befehl'] == 'pruefe':
        args = dict(args, datei=erlaubter_pfad(args['datei']))

    funktion = getattr(lp21, 'befehl_' + w['befehl'])
    argumente = w['baue'](args)

    puffer = io.StringIO()
    with contextlib.redirect_stdout(puffer):
        rc = funktion(argumente)
    text = puffer.getvalue().strip()

    if not text:
        text = '(keine Ausgabe)'
    fehler = isinstance(rc, int) and rc != 0
    # Geteilt und gekappt wird nur, was sich blättern lässt. Ein Zitat oder eine
    # einzelne Kompetenz geht ganz hinaus: ein gekürzter Wortlaut ist keiner.
    if 'seite' not in w['inputSchema']['properties']:
        return text, fehler
    return blaettere(text, seite), fehler


# Eine Seite Werkzeugausgabe. «e» in lp21_suche ergab vorher 443 KB in einer
# Antwort; das füllt den Kontext der Gegenstelle, ohne dass sie es merkt.
SEITE_ZEILEN = 150
SEITE_ZEICHEN = 24000
ZEILE_MAX = 400


def blaettere(text, seite):
    """Teilt lange Ausgaben in Seiten und sagt in der Fusszeile, was fehlt.

    Die Seiten sind fest, weil die Ausgabe der Befehle bei gleichem Index
    gleich ist: seite=2 liefert beim zweiten Aufruf genau die Fortsetzung.
    """
    zeilen = [z if len(z) <= ZEILE_MAX else z[:ZEILE_MAX] + ' …' for z in text.split('\n')]
    seiten, aktuell, groesse = [], [], 0
    for z in zeilen:
        if aktuell and (len(aktuell) >= SEITE_ZEILEN or groesse + len(z) + 1 > SEITE_ZEICHEN):
            seiten.append(aktuell)
            aktuell, groesse = [], 0
        aktuell.append(z)
        groesse += len(z) + 1
    seiten.append(aktuell)
    if len(seiten) == 1 and seite == 1:
        return '\n'.join(seiten[0])
    if seite > len(seiten):
        return ('[Seite %d gibt es nicht. Die Ausgabe hat %d Seiten, %d Zeilen.]'
                % (seite, len(seiten), len(zeilen)))
    vorher = sum(len(x) for x in seiten[:seite - 1])
    teil = seiten[seite - 1]
    fuss = ('[gekürzt: Seite %d von %d · Zeilen %d–%d von %d'
            % (seite, len(seiten), vorher + 1, vorher + len(teil), len(zeilen)))
    fuss += (' · weiter mit seite=%d]' % (seite + 1)) if seite < len(seiten) else ' · letzte Seite]'
    return '\n'.join(teil) + '\n\n' + fuss


def pruefe_argumente(w, args):
    """Das inputSchema durchsetzen, nicht nur bekanntgeben.

    Unbekannte Felder (additionalProperties: false) und falsche Typen werden
    abgelehnt, bevor sie lp21 erreichen. Vorher lief eine Zahl als Code bis
    zu «'int' object has no attribute 'upper'».
    """
    schema = w['inputSchema']
    felder = schema.get('properties', {})
    if schema.get('additionalProperties') is False:
        fremd = sorted(set(args) - set(felder))
        if fremd:
            raise Abgelehnt('Unbekannte Felder für %s: %s. Erlaubt sind: %s.'
                            % (w['name'], ', '.join(fremd), ', '.join(sorted(felder)) or '—'))
    for feld, wert in args.items():
        art = felder.get(feld, {})
        typ = art.get('type')
        if typ == 'string':
            ok = isinstance(wert, str) and len(wert) <= 4096
        elif typ == 'boolean':
            ok = isinstance(wert, bool)
        elif typ == 'integer':
            ok = (isinstance(wert, int) and not isinstance(wert, bool)
                  and wert >= art.get('minimum', wert) and wert <= 100000)
        elif typ == 'array':
            ok = (isinstance(wert, list) and len(wert) <= 100
                  and all(isinstance(x, str) and len(x) <= 64 for x in wert))
        else:
            ok = True
        if not ok:
            raise Abgelehnt('«%s» hat nicht den erwarteten Typ (%s).' % (feld, typ))


# ------------------------------------------------------------- Protokoll

def antwort(rid, ergebnis):
    return {'jsonrpc': '2.0', 'id': rid, 'result': ergebnis}


def fehlerantwort(rid, code, nachricht):
    return {'jsonrpc': '2.0', 'id': rid, 'error': {'code': code, 'message': nachricht}}


def verteile(anfrage):
    """Beantwortet eine JSON-RPC-Nachricht. None heisst: keine Antwort senden."""
    if not isinstance(anfrage, dict):
        return fehlerantwort(None, -32600, 'Anfrage muss ein JSON-Objekt sein.')
    methode = anfrage.get('method')
    rid = anfrage.get('id')
    params = anfrage.get('params') or {}
    if not isinstance(params, dict):
        return fehlerantwort(rid, -32602, '«params» muss ein Objekt sein.')

    if methode == 'initialize':
        gewuenscht = params.get('protocolVersion')
        fassung = gewuenscht if gewuenscht in UNTERSTUETZTE_FASSUNGEN else UNTERSTUETZTE_FASSUNGEN[0]
        return antwort(rid, {
            'protocolVersion': fassung,
            'capabilities': {'tools': {'listChanged': False}},
            'serverInfo': {'name': SERVER_NAME, 'version': SERVER_VERSION},
        })

    # Benachrichtigungen tragen keine id und werden nicht beantwortet.
    if methode == 'notifications/initialized':
        return None

    if methode == 'ping':
        return antwort(rid, {})

    if methode == 'tools/list':
        return antwort(rid, {'tools': werkzeugliste()})

    if methode == 'tools/call':
        name = params.get('name')
        args = params.get('arguments') or {}
        try:
            text, fehler = rufe_werkzeug(name, args)
            return antwort(rid, {'content': [{'type': 'text', 'text': text}],
                                 'isError': fehler})
        except UnbekanntesWerkzeug as e:
            return fehlerantwort(rid, -32601, str(e))
        except (FehlendesFeld, Abgelehnt) as e:
            # Als Werkzeugfehler, nicht als Protokollfehler: so bekommt das
            # Modell den Satz im Wortlaut zurück und kann den Aufruf berichtigen.
            return antwort(rid, {'content': [{'type': 'text', 'text': str(e)}],
                                 'isError': True})
        except Exception as e:
            melde('Werkzeug %r gescheitert: %s\n%s' % (name, e, traceback.format_exc()))
            # Ein abgestuerztes Werkzeug ist kein Protokollfehler: das Modell
            # soll die Ursache lesen und es anders versuchen koennen.
            return antwort(rid, {
                'content': [{'type': 'text',
                             'text': '%s: %s' % (type(e).__name__, e)}],
                'isError': True})

    # Dieser Server bietet weder Ressourcen noch Vorlagen an; leere Listen
    # sind die richtige Antwort, damit die Gegenstelle nicht in einen Fehler
    # laeuft, nur weil sie danach fragt.
    if methode in ('resources/list', 'resources/templates/list', 'prompts/list'):
        schluessel = 'resourceTemplates' if methode.endswith('templates/list') \
            else methode.split('/')[0]
        return antwort(rid, {schluessel: []})

    if rid is not None:
        return fehlerantwort(rid, -32601, 'unbekannte Methode: %s' % methode)
    return None


def sende(erg):
    """Eine Antwort schreiben. False heisst: die Gegenstelle ist weg."""
    try:
        # Ein einzelnes Surrogat — etwa aus einem kaputt kodierten
        # Dateinamen — liesse sich nicht nach UTF-8 schreiben und
        # beendete den ganzen Prozess. Für einen stdio-Server heisst
        # das: die Gegenstelle verliert das Werkzeug für die restliche
        # Sitzung. Lieber ein ersetztes Zeichen als ein toter Server.
        zeile = json.dumps(erg, ensure_ascii=False)
        zeile = zeile.encode('utf-8', 'replace').decode('utf-8')
        sys.stdout.write(zeile + '\n')
        sys.stdout.flush()
    except BrokenPipeError:
        return False
    except (ValueError, TypeError, RecursionError) as e:
        melde('Antwort nicht schreibbar: %s' % e)
    return True


def hauptschleife():
    """Zeilenweise JSON über stdin/stdout, bis die Gegenstelle schliesst.

    Keine Eingabe darf den Prozess beenden: kein ungültiges UTF-8, kein
    JSON, das kein Objekt ist, kein leerer Stapel. Sonst verliert die
    Gegenstelle das Werkzeug für die restliche Sitzung.
    """
    eingabe = getattr(sys.stdin, 'buffer', sys.stdin)
    for roh in eingabe:
        if isinstance(roh, bytes):
            roh = roh.decode('utf-8', 'replace')
        zeile = roh.strip()
        if not zeile:
            continue
        try:
            anfrage = json.loads(zeile)
        except (ValueError, RecursionError) as e:
            melde('unlesbare Zeile: %s' % e)
            if not sende(fehlerantwort(None, -32700, 'Parse error')):
                return
            continue

        # Ein Stapel mehrerer Nachrichten ist zulässig, ein leerer nicht.
        if isinstance(anfrage, list) and not anfrage:
            if not sende(fehlerantwort(None, -32600, 'leerer Stapel')):
                return
            continue
        stapel = anfrage if isinstance(anfrage, list) else [anfrage]
        for einzeln in stapel:
            try:
                erg = verteile(einzeln)
            except Exception as e:
                melde('Verteiler gescheitert: %s\n%s' % (e, traceback.format_exc()))
                rid = einzeln.get('id') if isinstance(einzeln, dict) else None
                erg = fehlerantwort(rid, -32603, str(e))
            if erg is None:
                continue
            if not sende(erg):
                return


def main():
    # lp21.py stellt stdout beim Import auf UTF-8; für das Protokoll ist das
    # richtig, hier nur noch stderr nachziehen.
    if hasattr(sys.stderr, 'reconfigure'):
        sys.stderr.reconfigure(encoding='utf-8')
    melde('bereit — %s %s, Index: %s' % (
        SERVER_NAME, SERVER_VERSION,
        'vorhanden' if os.path.exists(lp21.INDEX) else 'FEHLT, zuerst lp21_index aufrufen'))
    try:
        hauptschleife()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
