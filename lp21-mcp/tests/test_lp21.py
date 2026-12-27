#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Automatische Prüfungen für lp21.py und server.py.

Zwei Teile:

* Mit einem erfundenen Mini-Index. Er enthält keinen Lehrplantext und läuft
  deshalb überall, auch in CI, wo es keinen Index geben darf.
* Mit dem echten Index, falls einer auf dem Rechner liegt (LP21_ECHT oder der
  gewöhnliche Datenort): Rundlauf über alle Codes und Stufen plus erfundene
  Varianten. Ohne Index werden diese Tests übersprungen.

Aufruf: python3 -m unittest discover -s lp21-mcp/tests -v
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

HIER = os.path.dirname(os.path.abspath(__file__))
WURZEL = os.path.dirname(HIER)
LP21 = os.path.join(WURZEL, 'lp21.py')
SERVER = os.path.join(WURZEL, 'server.py')
BASIS = 'https://be.lehrplan.ch'


def stufe(code, buchstabe, text):
    return {'code': code + '.' + buchstabe, 'zyklus': '1', 'text': [text], 'begriffe': []}


def eintrag(code, titel, stufen):
    return {'seite': 'a|0|' + code, 'permalink': BASIS + '/x' + code.replace('.', ''),
            'titel': titel, 'pfad': ['Erfundenes Fach', 'Erfundener Bereich'],
            'handlungsaspekt': 'Erfunden', 'stufen': stufen,
            'vorangehend': [], 'nachfolgend': []}


# Erfunden, nicht aus dem Lehrplan. Zwei Codeformen, wie sie dort vorkommen:
# Kürzel aus Buchstaben und Kürzel mit Ziffer (Fremdsprachen), Stufen a und 1a.
MINI = {
    'XY.1.A.1': eintrag('XY.1.A.1', 'Die Testpersonen können Kieselsteine nach Farbe ordnen.',
                        [stufe('XY.1.A.1', 'a', 'können Kieselsteine nach Farbe und Form ordnen'),
                         stufe('XY.1.A.1', 'b', 'können Kieselsteine nach Gewicht sortieren')]),
    'QZ9K.2.B.3': eintrag('QZ9K.2.B.3', 'Die Testpersonen können Wolkenformen beschreiben.',
                          [stufe('QZ9K.2.B.3', '1a', 'können Wolkenformen mit eigenen Worten beschreiben')]),
}
UEFA = {'Gruppe %d' % i: {'untertitel': 'Untertitel %d' % i,
                          'aussagen': ['können erfundene Aussage Nummer %d prüfen' % i]}
        for i in range(1, 10)}


def lauf(args, daten, cwd=None, eingabe=None, env_extra=None):
    env = dict(os.environ, LP21_DATEN=daten, LP21_CACHE=os.path.join(daten, 'cache'))
    env.update(env_extra or {})
    return subprocess.run([sys.executable] + args, cwd=cwd, env=env, input=eingabe,
                          capture_output=True, timeout=120)


class MitMiniIndex(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.daten = os.path.join(self.tmp, 'daten')
        self.arbeit = os.path.join(self.tmp, 'arbeit')
        os.makedirs(self.daten)
        os.makedirs(self.arbeit)
        with open(os.path.join(self.daten, 'index.json'), 'w', encoding='utf-8') as f:
            json.dump(MINI, f, ensure_ascii=False)
        with open(os.path.join(self.daten, 'ueberfachlich.json'), 'w', encoding='utf-8') as f:
            json.dump(UEFA, f, ensure_ascii=False)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def datei(self, name, inhalt):
        p = os.path.join(self.arbeit, name)
        with open(p, 'w', encoding='utf-8') as f:
            f.write(inhalt)
        return p

    def pruefe(self, inhalt, name='t.md'):
        p = self.datei(name, inhalt)
        r = lauf([LP21, 'pruefe', p], self.daten)
        return r.returncode, r.stdout.decode('utf-8')

    def mit_index(self, idx):
        with open(os.path.join(self.daten, 'index.json'), 'w', encoding='utf-8') as f:
            json.dump(idx, f, ensure_ascii=False)

    def docx(self, koerper, name='t.docx', roh=False):
        p = os.path.join(self.arbeit, name)
        with zipfile.ZipFile(p, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('word/document.xml',
                       koerper if roh else '<w:document>%s</w:document>' % koerper)
        r = lauf([LP21, 'pruefe', p], self.daten)
        return r.returncode, r.stdout.decode('utf-8')

    # ---- pruefe: Codes und Stufen

    def test_gueltige_codes_und_stufen(self):
        rc, aus = self.pruefe('XY.1.A.1, XY.1.A.1.a, QZ9K.2.B.3, QZ9K.2.B.3.1a\n')
        self.assertEqual(rc, 0, aus)
        self.assertIn('2 Codes, 0 unbekannt · 2 Stufen, 0 unbekannt', aus)

    def test_fehlformen_der_stufen_schlagen_fehl(self):
        for v in ('XY.1.A.1.z', 'XY.1.A.1.zz', 'XY.1.A.1.9', 'XY.1.A.1.1a', 'QZ9K.2.B.3.a'):
            rc, aus = self.pruefe('Text %s\n' % v)
            self.assertEqual(rc, 1, v + '\n' + aus)
            self.assertIn('UNBEKANNT ' + v, aus)

    def test_versionsnummer_ist_kein_code(self):
        rc, aus = self.pruefe('Erstellt mit H5P V1.2.3, siehe XY.1.A.1\n')
        self.assertEqual(rc, 0, aus)
        self.assertIn('1 Codes, 0 unbekannt', aus)
        # Ein verschriebenes Fremdsprachenkürzel bleibt ein Befund.
        rc, aus = self.pruefe('FS1.2.B.3\n')
        self.assertEqual(rc, 1, aus)
        self.assertIn('UNBEKANNT FS1.2.B.3', aus)

    # ---- zitat: Stufen a und 1a

    def zitat(self, code):
        r = lauf([LP21, 'zitat', code], self.daten)
        return r.returncode, r.stdout.decode('utf-8')

    def test_zitat_kennt_beide_stufenformen(self):
        for code, wortlaut in (('XY.1.A.1.b', 'können Kieselsteine nach Gewicht sortieren'),
                               ('QZ9K.2.B.3.1a', 'können Wolkenformen mit eigenen Worten beschreiben'),
                               ('qz9k.2.b.3.1A', 'können Wolkenformen mit eigenen Worten beschreiben')):
            rc, aus = self.zitat(code)
            self.assertEqual(rc, 0, code + '\n' + aus)
            self.assertIn('«%s»' % wortlaut, aus)
            self.assertIn('Quellenangabe', aus)

    def test_zitat_nennt_fehlende_stufe(self):
        for code in ('XY.1.A.1.z', 'QZ9K.2.B.3.a', 'QZ9K.2.B.3.2a'):
            rc, aus = self.zitat(code)
            self.assertEqual(rc, 1, code + '\n' + aus)
            self.assertIn('Stufe %s gibt es bei' % code.split('.')[-1], aus)

    def test_zitat_ohne_stufe(self):
        rc, aus = self.zitat('XY.1.A.1')
        self.assertEqual(rc, 0, aus)
        self.assertNotIn('Kompetenzstufe a', aus)

    def test_zitat_mit_abgekuerztem_code_und_stufe(self):
        rc, aus = self.zitat('QZ9K.2.1a')
        self.assertEqual(rc, 0, aus)
        self.assertIn('Kompetenzstufe 1a', aus)
        # XY.1.A ist selbst ein Codeanfang und deshalb keine Stufe a.
        rc, aus = self.zitat('XY.1.A')
        self.assertEqual(rc, 0, aus)
        self.assertNotIn('lautet die Kompetenzstufe', aus)

    def test_pruefe_nimmt_das_eigene_zitat_an(self):
        punkte = ['können Kieselsteine nach Farbe und Form ordnen',
                  'können die Ordnung begründen und mit anderen vergleichen']
        idx = json.loads(json.dumps(MINI))
        idx['XY.1.A.1']['stufen'][0]['text'] = punkte
        self.mit_index(idx)
        rc, aus = self.zitat('XY.1.A.1.a')
        ganz = ' '.join(punkte)
        self.assertIn('«%s»' % ganz, aus)
        rc, aus = self.pruefe('XY.1.A.1.a: «%s»\n' % ganz)
        self.assertEqual(rc, 0, aus)
        rc, aus = self.pruefe('Ohne Code: «%s»\n' % ganz)
        self.assertEqual(rc, 0, aus)
        # Unter fremdem Code bleibt es ein Befund.
        rc, aus = self.pruefe('QZ9K.2.B.3: «%s»\n' % ganz)
        self.assertEqual(rc, 1, aus)
        self.assertIn('steht unter XY.1.A.1.a', aus)
        # Ein einzelner Punkt ist vollständig und nicht «gekürzt».
        rc, aus = self.pruefe('XY.1.A.1.a: «%s»\n' % punkte[0])
        self.assertEqual(rc, 0, aus)
        self.assertIn('0 gekürzt', aus)

    def test_kurze_zitate_werden_genannt(self):
        rc, aus = self.pruefe('Das Wort «Farbe» steht in XY.1.A.1.\n')
        self.assertEqual(rc, 0, aus)
        self.assertIn('1 in «…» unter 12 Zeichen, nicht verglichen', aus)

    def test_erfundener_code_mit_ziffer_im_kuerzel(self):
        rc, aus = self.pruefe('QZ9K.7.Z.7\n')
        self.assertEqual(rc, 1, aus)
        self.assertIn('UNBEKANNT QZ9K.7.Z.7', aus)

    def test_zitat_unter_falschem_code(self):
        rc, aus = self.pruefe('QZ9K.2.B.3: «können Kieselsteine nach Farbe und Form ordnen»\n')
        self.assertEqual(rc, 1, aus)
        rc, aus = self.pruefe('XY.1.A.1: «können Kieselsteine nach Farbe und Form ordnen»\n')
        self.assertEqual(rc, 0, aus)

    # ---- pruefe: Dateien

    def test_nur_unterstuetzte_formate(self):
        p = self.datei('geheim.conf', '«geheimer Wert der nie erscheinen darf»')
        r = lauf([LP21, 'pruefe', p], self.daten)
        self.assertEqual(r.returncode, 1)
        self.assertNotIn(b'geheimer Wert', r.stdout)

    def test_geraet_wird_abgewiesen(self):
        if not os.path.exists('/dev/zero'):
            self.skipTest('kein /dev/zero')
        r = lauf([LP21, 'pruefe', '/dev/zero'], self.daten)
        self.assertEqual(r.returncode, 1)

    def test_docx_liest_nebenteile_und_ignoriert_geloeschtes(self):
        p = os.path.join(self.arbeit, 't.docx')
        with zipfile.ZipFile(p, 'w') as z:
            z.writestr('word/document.xml', '<w:document><w:p><w:t>XY.1.A.1</w:t></w:p>'
                       '<w:p><w:delText>XY.8.Z.8</w:delText></w:p></w:document>')
            z.writestr('word/footer1.xml', '<w:ftr><w:p><w:t>XY.1.A.1.zz</w:t></w:p></w:ftr>')
            z.writestr('word/footnotes.xml', '<w:footnotes><w:p><w:t>QZ9K.9.A.9</w:t></w:p></w:footnotes>')
        r = lauf([LP21, 'pruefe', p], self.daten)
        aus = r.stdout.decode('utf-8')
        self.assertIn('UNBEKANNT XY.1.A.1.zz', aus)
        self.assertIn('UNBEKANNT QZ9K.9.A.9', aus)
        self.assertNotIn('XY.8.Z.8', aus)

    def test_code_in_markdown_kursiv(self):
        # Für \b ist der Unterstrich ein Buchstabe: _XY.9.A.9_ blieb ungeprüft.
        for rahmen in ('_%s_', '__%s__', '*%s*', '_(%s)_'):
            rc, aus = self.pruefe('Ziel: ' + rahmen % 'XY.9.A.9' + '\n')
            self.assertEqual(rc, 1, rahmen + '\n' + aus)
            self.assertIn('UNBEKANNT XY.9.A.9', aus)
            rc, aus = self.pruefe('Ziel: ' + rahmen % 'XY.1.A.1.z' + '\n')
            self.assertEqual(rc, 1, rahmen + '\n' + aus)
            rc, aus = self.pruefe('Ziel: ' + rahmen % 'XY.1.A.1.a' + '\n')
            self.assertEqual(rc, 0, rahmen + '\n' + aus)
        # Auch als Anker: das Zitat gehört zum kursiven Code, nicht zum früheren.
        rc, aus = self.pruefe('XY.1.A.1 und _QZ9K.2.B.3.1a_ '
                              '«können Wolkenformen mit eigenen Worten beschreiben»\n')
        self.assertEqual(rc, 0, aus)
        # Ein Dateiname ist keine Kursivschrift: hier wird nichts zitiert.
        rc, aus = self.pruefe('Siehe Planung_XY.1.A.1.docx.\n')
        self.assertEqual(rc, 0, aus)

    def test_docx_tabulator_und_umbruch_trennen(self):
        # Ohne Trennung klebt der Folgetext am Code: ein erfundener Code fiel
        # still durch, ein richtiger wurde als unbekannt gemeldet.
        for trenner in ('<w:tab/>', '<w:br/>', '<w:cr/>', '<w:br w:type="page"/>',
                        '<w:ptab w:relativeTo="margin" w:alignment="right" w:leader="none"/>'):
            naht = '</w:t></w:r><w:r>%s<w:t>' % trenner
            rc, aus = self.docx('<w:p><w:r><w:t>XY.9.A.9%sText</w:t></w:r></w:p>' % naht)
            self.assertEqual(rc, 1, trenner + '\n' + aus)
            self.assertIn('UNBEKANNT XY.9.A.9', aus)
            rc, aus = self.docx('<w:p><w:r><w:t>XY.1.A.1.a%sText</w:t></w:r></w:p>' % naht)
            self.assertEqual(rc, 0, trenner + '\n' + aus)

    def test_docx_code_ueber_mehrere_laeufe(self):
        # Word zerlegt Text gern in Läufe; ein Code bleibt dabei ein Code.
        rc, aus = self.docx('<w:p><w:r><w:t>XY.1.</w:t></w:r><w:r><w:t>A.1</w:t></w:r></w:p>')
        self.assertEqual(rc, 0, aus)
        self.assertIn('1 Codes, 0 unbekannt', aus)

    def test_praeparierte_dateien_halten_nicht_auf(self):
        # Kleine Dateien, an denen sich die Suchmuster früher quadratisch
        # festliefen, bevor das Zeitbudget überhaupt begann.
        for koerper in ('<' * 200000, '<w:tab ' * 80000, '<w:delText>' * 40000, '<w:delText ' * 80000,
                        '<w:p><w:t>- können%sx</w:t></w:p>' % (' ' * 200000)):
            ab = time.time()
            self.docx(koerper, roh=True)
            self.assertLess(time.time() - ab, 10, koerper[:24])
        ab = time.time()
        self.pruefe('«' * 100000)
        self.assertLess(time.time() - ab, 10, 'offene Anführungszeichen')

    def test_zip_bombe(self):
        p = os.path.join(self.arbeit, 'bombe.docx')
        with zipfile.ZipFile(p, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('word/document.xml', b'\0' * (60 * 1024 * 1024))
        r = lauf([LP21, 'pruefe', p], self.daten)
        self.assertEqual(r.returncode, 1)
        self.assertIn('zu gross', r.stdout.decode('utf-8'))

    # ---- Index: Prüfung und Manifest

    def test_status_ok(self):
        r = lauf([LP21, 'status'], self.daten)
        # Der Mini-Index ist absichtlich zu klein für die Bestandsschwelle,
        # muss aber die Formprüfung bestehen.
        self.assertIn('alle 2 Einträge formal in Ordnung', r.stdout.decode('utf-8'))

    def test_beschaedigter_index_wird_abgewiesen(self):
        kaputt = dict(MINI)
        kaputt['XY.1.A.1'] = dict(MINI['XY.1.A.1'], stufen=[stufe('AB.1.1', 'a', 'x')])
        with open(os.path.join(self.daten, 'index.json'), 'w', encoding='utf-8') as f:
            json.dump(kaputt, f)
        r = lauf([LP21, 'zeige', 'XY.1.A.1'], self.daten)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('beschädigt', r.stdout.decode('utf-8'))
        with open(os.path.join(self.daten, 'index.json'), 'w') as f:
            f.write('{kaputt')
        r = lauf([LP21, 'status'], self.daten)
        self.assertEqual(r.returncode, 1)
        self.assertNotIn(b'Traceback', r.stdout + r.stderr)

    def test_manifest_pruefsumme(self):
        code = ('import lp21, json; idx = lp21.lade_index(); '
                'lp21.schreibe_manifest(idx, "voll", [], 0, [], [])')
        r = lauf(['-c', code], self.daten, cwd=WURZEL)
        self.assertEqual(r.returncode, 0, r.stderr)
        r = lauf([LP21, 'status'], self.daten)
        self.assertIn('voll-Lauf', r.stdout.decode('utf-8'))
        self.assertNotIn('Prüfsumme', r.stdout.decode('utf-8'))
        with open(os.path.join(self.daten, 'index.json'), 'a') as f:
            f.write(' ')
        r = lauf([LP21, 'status'], self.daten)
        self.assertEqual(r.returncode, 1)
        self.assertIn('Prüfsumme', r.stdout.decode('utf-8'))

    # ---- Index: Aufbau gegen eine erfundene Quelle

    KOPF = ('<span class="font_ganzercode">%s</span>'
            '<div class="kompetenztitel"><p>Neuer Titel</p></div>')
    STUFE = ('<div class="komp_cell kompetenz_lit" title="%s.a">a</div>'
             '<div class="kompetenz_text"><ul><li>können Kiesel ordnen</li></ul></div>')
    GRUPPE = ('<div class="ek_absatz"><div class="marginalie"><h4>Gruppe %d</h4></div>'
              '<div class="ek_text"><ul><li>können etwas Erfundenes tun</li></ul></div></div>')

    def baue_index(self, kaputt, inhalt=None, gruppen=0):
        """Voller Lauf gegen eine erfundene Quelle mit acht Fachbereichen.

        «kaputt» ist die Seite, die nicht kommt; mit «inhalt» kommt sie, aber
        mit diesem Inhalt.
        """
        seiten = {'b|1|%d' % n: 'index.php?code=a|1|1' for n in range(1, 9)}
        seiten[''] = ' '.join('index.php?code=' + c for c in sorted(seiten))
        seiten['b|1|2'] = 'index.php?code=a|1|2'
        for seite, code in (('a|1|1', 'XY.1.A.1'), ('a|1|2', 'QZ9K.2.B.3')):
            seiten[seite] = (self.KOPF + self.STUFE) % (code, code)
        if inhalt is not None:
            seiten[kaputt], kaputt = inhalt, None
        programm = (
            "import json, sys; sys.path.insert(0, %r)\n"
            "import lp21\n"
            "SEITEN, KAPUTT, UEBER = json.loads(%r)\n"
            "def hole(code, frisch=False):\n"
            "    if code == KAPUTT: raise lp21.AbrufFehler('nicht erreichbar')\n"
            "    return UEBER if code == lp21.UEFA_CODE else SEITEN[code]\n"
            "lp21.hole = hole\n"
            "sys.exit(lp21.befehl_index([]))\n"
            % (WURZEL, json.dumps([seiten, kaputt, ''.join(self.GRUPPE % n for n in range(gruppen))])))
        r = lauf(['-c', programm], self.daten)
        with open(os.path.join(self.daten, 'index.json'), encoding='utf-8') as f:
            return r, json.load(f)

    def test_unlesbare_seite_loescht_keine_kompetenz(self):
        # Nicht erreichbar, oder erreichbar ohne das, was darauf stehen müsste:
        # eine Wartungsseite kommt mit Status 200. Die Seitenadressen im alten
        # Index sind andere als heute; über sie lässt sich nichts zuordnen.
        for kaputt, inhalt in (('b|1|2', None), ('a|1|2', None), ('b|1|2', 'Wartung'),
                               ('', 'index.php?code=b|1|1'), ('a|1|2', 'Wartung'),
                               ('a|1|2', self.KOPF % 'QZ9K.2.B.3')):
            idx = json.loads(json.dumps(MINI))
            idx['QZ9K.2.B.3']['seite'] = 'a|1|9'
            self.mit_index(idx)
            r, neu = self.baue_index(kaputt, inhalt)
            aus = r.stdout.decode('utf-8')
            self.assertEqual(r.returncode, 1, aus + r.stderr.decode('utf-8'))
            self.assertEqual(neu['XY.1.A.1']['titel'], 'Neuer Titel', kaputt)
            self.assertEqual(neu.get('QZ9K.2.B.3'), idx['QZ9K.2.B.3'], kaputt + '\n' + aus)
            self.assertIn('1 Seiten waren nicht lesbar', aus)

    def test_entfallene_kompetenz_geht_nur_ohne_luecke(self):
        idx = json.loads(json.dumps(MINI))
        idx['XY.7.A.7'] = json.loads(json.dumps(MINI['XY.1.A.1']).replace('XY.1.A.1', 'XY.7.A.7'))
        self.mit_index(idx)
        r, neu = self.baue_index(None)
        self.assertEqual(sorted(neu), ['QZ9K.2.B.3', 'XY.1.A.1'], r.stdout.decode('utf-8'))

    def test_unvollstaendiges_ueberfachliches_ersetzt_nichts(self):
        pfad = os.path.join(self.daten, 'ueberfachlich.json')

        def steht():
            with open(pfad, encoding='utf-8') as f:
                return json.load(f)
        for gruppen in (0, 3):
            r, _ = self.baue_index(None, gruppen=gruppen)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(steht(), UEFA, gruppen)
        self.baue_index(None, gruppen=9)
        self.assertEqual(len(steht()), 9)
        os.remove(pfad)
        self.baue_index(None, gruppen=3)
        self.assertEqual(len(steht()), 3)

    # ---- MCP-Server

    def mcp(self, zeilen, env_extra=None):
        roh = b''.join(z if isinstance(z, bytes) else (z + '\n').encode('utf-8') for z in zeilen)
        r = lauf([SERVER], self.daten, cwd=self.arbeit, eingabe=roh, env_extra=env_extra)
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace'))
        return [json.loads(z) for z in r.stdout.decode('utf-8').splitlines()]

    @staticmethod
    def call(rid, name, args):
        return json.dumps({'jsonrpc': '2.0', 'id': rid, 'method': 'tools/call',
                           'params': {'name': name, 'arguments': args}})

    def test_mcp_ueberlebt_kaputte_nachrichten(self):
        ping = '{"jsonrpc":"2.0","id":99,"method":"ping"}'
        aus = self.mcp(['null', '42', '"text"', '[null]', '[]', '{kaputt',
                        b'\xff\xfe{"a":1}\n', '{"jsonrpc":"2.0","id":5,"method":"tools/list","params":[1]}',
                        ping])
        self.assertEqual(aus[-1], {'jsonrpc': '2.0', 'id': 99, 'result': {}})
        self.assertTrue(all('error' in a for a in aus[:-1]))

    def test_mcp_ueberlebt_tief_verschachtelte_id(self):
        # Je nach Python-Fassung scheitert das Lesen oder erst das Schreiben.
        zeilen = ['{"jsonrpc":"2.0","id":%s1%s,"method":"ping"}' % ('[' * n, ']' * n)
                  for n in list(range(900, 1000, 2)) + [5000, 100000]]
        zeilen.append('{"jsonrpc":"2.0","id":99,"method":"ping"}\n')
        r = lauf([SERVER], self.daten, cwd=self.arbeit, eingabe='\n'.join(zeilen).encode('utf-8'))
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace'))
        # Nur die letzte Antwort: an den tiefen scheitert bis 3.11 auch dieses json.loads.
        self.assertEqual(json.loads(r.stdout.decode('utf-8').splitlines()[-1]),
                         {'jsonrpc': '2.0', 'id': 99, 'result': {}})

    def test_mcp_kuerzt_keinen_wortlaut(self):
        lang = 'können ' + 'Kieselsteine nach Farbe, Form und Gewicht ordnen und ' * 12 + 'vergleichen'
        idx = json.loads(json.dumps(MINI))
        idx['XY.1.A.1']['stufen'][0]['text'] = [lang]
        self.mit_index(idx)
        aus = self.mcp([self.call(1, 'lp21_zitat', {'code': 'XY.1.A.1.a'}),
                        self.call(2, 'lp21_zeige', {'code': 'XY.1.A.1'})])
        for a in aus:
            self.assertIn(lang, a['result']['content'][0]['text'])

    def test_mcp_schema(self):
        aus = self.mcp([self.call(1, 'lp21_zeige', {'code': 'XY.1.A.1', 'x': 1}),
                        self.call(2, 'lp21_zeige', {'code': 5}),
                        self.call(3, 'lp21_suche', {'text': 'e', 'seite': 0}),
                        self.call(4, 'lp21_zeige', {'code': 'XY.1.A.1'})])
        self.assertTrue(aus[0]['result']['isError'])
        self.assertTrue(aus[1]['result']['isError'])
        self.assertTrue(aus[2]['result']['isError'])
        self.assertFalse(aus[3]['result']['isError'])

    def test_mcp_pfadgrenzen(self):
        os.makedirs(os.path.join(self.arbeit, '.versteckt'))
        self.datei('.versteckt/n.md', '«geheimer Wert der nie erscheinen darf»')
        os.symlink(os.path.join(self.arbeit, '.versteckt', 'n.md'), os.path.join(self.arbeit, 'l.md'))
        self.datei('gut.md', 'XY.1.A.1\n')
        aus = self.mcp([self.call(1, 'lp21_pruefe', {'datei': '/etc/hostname'}),
                        self.call(2, 'lp21_pruefe', {'datei': '../daten/index.json'}),
                        self.call(3, 'lp21_pruefe', {'datei': '.versteckt/n.md'}),
                        self.call(4, 'lp21_pruefe', {'datei': 'l.md'}),
                        self.call(5, 'lp21_pruefe', {'datei': 'gut.md'})])
        for a in aus[:4]:
            self.assertTrue(a['result']['isError'], a)
            self.assertNotIn('geheimer Wert', a['result']['content'][0]['text'])
        self.assertFalse(aus[4]['result']['isError'], aus[4])

    def test_mcp_seiten(self):
        viel = '\n'.join('XY.1.A.%d' % i for i in range(2, 402))
        self.datei('viel.md', viel)
        aus = self.mcp([self.call(1, 'lp21_pruefe', {'datei': 'viel.md'}),
                        self.call(2, 'lp21_pruefe', {'datei': 'viel.md', 'seite': 99})])
        t = aus[0]['result']['content'][0]['text']
        self.assertTrue(len(t) < 30000)
        self.assertIn('weiter mit seite=2', t)
        self.assertIn('gibt es nicht', aus[1]['result']['content'][0]['text'])


def echter_datenort():
    for kandidat in (os.environ.get('LP21_ECHT'), WURZEL,
                     os.path.join(os.path.expanduser('~'), '.local', 'share', 'lp21')):
        if kandidat and os.path.exists(os.path.join(kandidat, 'index.json')):
            return kandidat
    return None


@unittest.skipUnless(echter_datenort(), 'kein echter Index auf diesem Rechner')
class Rundlauf(unittest.TestCase):
    """Alle Codes und Stufen des echten Index müssen als gültig erkannt werden,
    jede erfundene Abwandlung als unbekannt. Der Index bleibt auf dem Rechner;
    die Prüfdateien entstehen im Temp-Ordner und werden gelöscht."""

    @classmethod
    def setUpClass(cls):
        cls.daten = echter_datenort()
        with open(os.path.join(cls.daten, 'index.json'), encoding='utf-8') as f:
            cls.idx = json.load(f)
        cls.tmp = tempfile.mkdtemp()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp)

    def pruefe(self, zeilen):
        p = os.path.join(self.tmp, 'r.md')
        with open(p, 'w', encoding='utf-8') as f:
            f.write('\n\n'.join(zeilen) + '\n')
        r = lauf([LP21, 'pruefe', p], self.daten)
        return r.returncode, r.stdout.decode('utf-8')

    def test_alle_codes_und_stufen(self):
        codes = sorted(self.idx)
        stufen = sorted(s['code'] for e in self.idx.values() for s in e['stufen'])
        rc, aus = self.pruefe(codes + stufen)
        self.assertIn('%d Codes, 0 unbekannt · %d Stufen, 0 unbekannt'
                      % (len(codes), len(stufen)), aus)
        self.assertEqual(rc, 0)

    def test_jede_stufe_laesst_sich_zitieren(self):
        # In einem Prozess mit einmal geladenem Index; 2254 Aufrufe einzeln
        # brauchten Minuten.
        programm = (
            "import contextlib, io, sys\n"
            "sys.path.insert(0, %r)\n"
            "import lp21\n"
            "idx = lp21.lade_index()\n"
            "lp21.lade_index = lambda pruefen=True: idx\n"
            "fehlt = []\n"
            "for e in idx.values():\n"
            "    for s in e['stufen']:\n"
            "        aus = io.StringIO()\n"
            "        with contextlib.redirect_stdout(aus):\n"
            "            rc = lp21.befehl_zitat([s['code']])\n"
            "        if rc or ' '.join(s['text']) not in aus.getvalue():\n"
            "            fehlt.append(s['code'])\n"
            "print(len(fehlt), ' '.join(fehlt[:10]))\n" % WURZEL)
        r = lauf(['-c', programm], self.daten)
        self.assertEqual(r.stdout.decode('utf-8').strip(), '0', r.stderr.decode('utf-8')[-600:])

    def test_mcp_liefert_jeden_wortlaut_ganz(self):
        programm = (
            "import sys\n"
            "sys.path.insert(0, %r)\n"
            "import lp21, server\n"
            "idx = lp21.lade_index()\n"
            "lp21.lade_index = lambda pruefen=True: idx\n"
            "fehlt = []\n"
            "for c, e in idx.items():\n"
            "    aus, _ = server.rufe_werkzeug('lp21_zeige', {'code': c})\n"
            "    kurz, _ = server.rufe_werkzeug('lp21_zitat', {'code': c})\n"
            "    if e['titel'] not in kurz or not all(t in aus for s in e['stufen'] for t in s['text']):\n"
            "        fehlt.append(c)\n"
            "    for s in e['stufen']:\n"
            "        aus, _ = server.rufe_werkzeug('lp21_zitat', {'code': s['code']})\n"
            "        if ' '.join(s['text']) not in aus:\n"
            "            fehlt.append(s['code'])\n"
            "print(len(fehlt), ' '.join(fehlt[:10]))\n" % WURZEL)
        r = lauf(['-c', programm], self.daten)
        self.assertEqual(r.stdout.decode('utf-8').strip(), '0', r.stderr.decode('utf-8')[-600:])

    def test_erfundene_varianten(self):
        codes, stufen = set(), set()
        alle_stufen = {s['code'] for e in self.idx.values() for s in e['stufen']}
        for c in self.idx:
            teile = c.split('.')
            codes.add('.'.join(teile[:-1] + [str(int(teile[-1]) + 50)]))
            stufen.update({c + '.zz', c + '.99', c + '.1aa'})
        codes -= set(self.idx)
        stufen -= alle_stufen
        rc, aus = self.pruefe(sorted(codes | stufen))
        self.assertEqual(rc, 1)
        # Bei den Stufen-Varianten erscheint der Elterncode selbst zu Recht als
        # ok; gezählt wird deshalb, nicht nach «ok» gesucht.
        self.assertIn('%d unbekannt · %d Stufen, %d unbekannt'
                      % (len(codes), len(stufen), len(stufen)), aus)

    def test_wortlaute_unter_eigenem_code(self):
        zeilen = []
        for e in self.idx.values():
            for s in e['stufen']:
                for t in s['text']:
                    if len(t) >= 20 and '«' not in t and '»' not in t:
                        zeilen.append('%s\n«%s»' % (s['code'], t))
                        break
                # So gibt zitat eine Stufe mit mehreren Punkten aus.
                ganz = ' '.join(s['text'])
                if len(s['text']) > 1 and '«' not in ganz and '»' not in ganz:
                    zeilen.append('%s\n«%s»' % (s['code'], ganz))
        for i in range(0, len(zeilen), 400):
            rc, aus = self.pruefe(zeilen[i:i + 400])
            self.assertEqual(rc, 0, '\n'.join(l for l in aus.splitlines()
                                              if 'PRUEFEN' in l or 'statt' in l)[:3000])


if __name__ == '__main__':
    unittest.main()
