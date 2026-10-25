import hashlib
import json
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pymupdf

from scripts.pdf_menu import LayoutError, clean_text, parse_pdf
from scripts.update import HOME, PRIMARY, main, pdf_links, update


def sample_pdf(weeks=8, broken=None, missing_header=False):
    document = pymupdf.open()
    monday = date(2026, 8, 10)
    for week in range(weeks):
        page = document.new_page(width=842, height=595)
        page.insert_text((2, 75), "Menü I", fontsize=9)
        page.insert_text((2, 167), "Menü II", fontsize=9)
        page.insert_text((2, 262), "Dessert", fontsize=9)
        for col in range(5):
            number = week * 5 + col
            day = monday + timedelta(days=7 * week + col)
            x = 68 + 154 * col
            if not (missing_header and col == 4):
                page.insert_text((x + 23, 62), day.strftime("%d.%m.%Y"), fontsize=9)
            page.insert_text((x, 90), f"Nudeln {number} mit Sauce (a1)", fontsize=9)
            page.insert_text((x, 192),
                             "Kartoffeln (a1" if number == broken else "siehe Menü I", fontsize=9)
            page.insert_text((x, 266), f"Apfel {number}", fontsize=9)
    result = document.tobytes()
    document.close()
    return result


class ParserTests(unittest.TestCase):
    def test_full_eight_week_document_and_weekday_mapping(self):
        result = parse_pdf(sample_pdf())
        self.assertEqual((result['start'], result['end'], result['pages']),
                         ('2026-08-10', '2026-10-02', 8))
        self.assertEqual(len(result['days']), 40)
        for day, value in result['days'].items():
            self.assertEqual(value['status'], 'ok', day)
            self.assertEqual(value['menu_i'], value['menu_ii'])
            self.assertTrue(value['menu_ii_from_i'])
        self.assertEqual(result['days']['2026-09-29']['menu_i'], 'Nudeln 36 mit Sauce (a1)')

    def test_uncertain_day_does_not_hide_neighbours(self):
        result = parse_pdf(sample_pdf(weeks=1, broken=2))['days']
        self.assertEqual(result['2026-08-12']['status'], 'uncertain')
        self.assertEqual(sum(v['status'] == 'ok' for v in result.values()), 4)

    def test_unknown_layout_rejected(self):
        with self.assertRaises(LayoutError):
            parse_pdf(sample_pdf(weeks=1, missing_header=True))
        with self.assertRaises(LayoutError):
            parse_pdf(b'not a PDF')

    def test_vegetarian_reference_to_fish_is_blocked(self):
        document = pymupdf.open()
        page = document.new_page(width=842, height=595)
        page.insert_text((2, 75), 'Menü I', fontsize=9)
        page.insert_text((2, 167), 'Menü II', fontsize=9)
        page.insert_text((2, 262), 'Dessert', fontsize=9)
        for col in range(5):
            x = 68 + 154 * col
            page.insert_text((x + 23, 62), (date(2026, 8, 10) + timedelta(days=col)).strftime('%d.%m.%Y'), fontsize=9)
            page.insert_text((x, 90), 'Fisch (F)' if col == 0 else 'Reis', fontsize=9)
            page.insert_text((x, 192), 'siehe Menü I', fontsize=9)
            page.insert_text((x, 266), 'Apfel', fontsize=9)
        result = parse_pdf(document.tobytes())
        document.close()
        self.assertEqual(result['days']['2026-08-10']['status'], 'uncertain')
        self.assertEqual(result['days']['2026-08-11']['status'], 'ok')

    def test_only_line_end_hyphen_joined(self):
        self.assertEqual(clean_text(['Roggen- und Dinkelbrot', 'mit Salat']),
                         'Roggen- und Dinkelbrot mit Salat')
        self.assertEqual(clean_text(['Tomaten-', 'Suppe']), 'Tomaten-Suppe')


class DiscoveryTests(unittest.TestCase):
    def test_scrapling_links_same_site_only(self):
        html = b'<a href="/plan.pdf">Speiseplan</a><a href="https://bad.example/evil.pdf">Speiseplan</a><a href="/bericht.pdf">Bericht</a>'
        links = pdf_links(html, HOME + '/organisation/')
        self.assertEqual([link.url for link in links], [HOME + '/plan.pdf'])

    def test_link_moved_to_another_school_page(self):
        page = HOME + '/organisation/'
        url = HOME + '/wp-content/uploads/2026/08/Speiseplan.pdf'
        inputs = {PRIMARY: b'<p>Der Speiseplan ist umgezogen.</p>',
                  page: f'<p>Aktueller <a href="{url}">Speiseplan</a></p>'.encode(),
                  url: sample_pdf()}
        result, _ = update(date(2026, 9, 29), get=lambda u: inputs[u], pages=lambda: [page])
        self.assertIn('2026-09-29', result['days'])
        self.assertEqual(result['days']['2026-09-29']['status'], 'ok')

    def test_source_changed_but_parser_failed_blocks_old_days(self):
        url = HOME + '/plan.pdf'
        old = {'sources': {url: {'url': url, 'start': '2026-08-10', 'end': '2026-10-02',
                                 'sha256': hashlib.sha256(b'%PDF-previous').hexdigest()}},
               'days': {'2026-09-29': {'status': 'ok', 'menu_i': 'Alt', 'source': url}}}
        html = f'<a href="{url}">Speiseplan</a>'.encode()
        inputs = {PRIMARY: html, url: b'%PDF-new-and-corrupted'}
        result, warnings = update(date(2026, 9, 29), old, get=lambda u: inputs[u], pages=lambda: [])
        self.assertEqual(result['days']['2026-09-29']['status'], 'uncertain')
        self.assertTrue(any('Import fehlgeschlagen' in warning for warning in warnings))

    def test_older_unlabelled_pdf_not_preferred(self):
        good = HOME + '/wp-content/uploads/2026/08/Speiseplan.pdf'
        page = f'<a href="{HOME}/wp-content/uploads/2024/11/47.2024.pdf">–</a><a href="{good}">Speiseplan 2026</a>'.encode()
        # The older candidate is rejected before parsing by its old date.
        older = pymupdf.open()
        oldpage = older.new_page()
        oldpage.insert_text((30, 30), '18.11.2024')
        old_bytes = older.tobytes()
        older.close()
        inputs = {PRIMARY: page, good: sample_pdf(), HOME + '/wp-content/uploads/2024/11/47.2024.pdf': old_bytes}
        result, warnings = update(date(2026, 9, 29), get=lambda u: inputs[u], pages=lambda: [])
        self.assertEqual(len(result['days']), 40)
        self.assertEqual(set(result['sources']), {good})
        self.assertEqual(warnings, ['Kein Folgeplan gefunden; vorhandener Plan endet am 2026-10-02'])

    def test_expired_plan_is_not_kept_as_an_archive(self):
        url = HOME + '/Speiseplan.pdf'
        inputs = {PRIMARY: f'<a href="{url}">Speiseplan</a>'.encode(), url: sample_pdf()}
        result, warnings = update(date(2026, 10, 3), get=lambda u: inputs[u], pages=lambda: [])
        self.assertEqual(result['days'], {})
        self.assertEqual(result['sources'], {})
        self.assertEqual(result['fallback_pdf']['url'], url)
        self.assertIn('Kein aktueller Speiseplan gefunden', warnings)

    def test_unchanged_checks_keep_snapshot_even_when_warnings_change(self):
        url = HOME + '/Speiseplan.pdf'
        inputs = {PRIMARY: f'<a href="{url}">Speiseplan</a>'.encode(), url: sample_pdf()}
        kwargs = {'get': lambda u: inputs[u], 'pages': lambda: []}
        old, warnings = update(date(2026, 9, 21), **kwargs)
        self.assertIn('published_at', old)
        self.assertEqual(warnings, [])
        old['published_at'] = '2026-08-10T06:00:00+00:00'
        # Repeated daily/manual checks, including new expiry warnings, do not
        # generate a new timestamp or a paid production deploy.
        result, warnings = update(date(2026, 9, 29), old, **kwargs)
        self.assertEqual(result, old)
        self.assertTrue(warnings)
        legacy = dict(old)
        legacy['checked_at'] = legacy.pop('published_at')
        result, _ = update(date(2026, 9, 30), legacy, **kwargs)
        self.assertEqual(result, legacy)

    def test_real_changes_and_expiry_publish_but_not_every_subsequent_check(self):
        url = HOME + '/Speiseplan.pdf'
        inputs = {PRIMARY: f'<a href="{url}">Speiseplan</a>'.encode(), url: sample_pdf()}
        kwargs = {'get': lambda u: inputs[u], 'pages': lambda: []}
        old, _ = update(date(2026, 9, 21), **kwargs)
        old['published_at'] = '2026-08-10T06:00:00+00:00'
        inputs[url] = sample_pdf(broken=2)
        result, _ = update(date(2026, 9, 22), old, **kwargs)
        self.assertNotEqual(result, old)
        self.assertNotEqual(result['published_at'], old['published_at'])
        self.assertEqual(result['days']['2026-08-12']['status'], 'uncertain')
        again, _ = update(date(2026, 9, 23), result, **kwargs)
        self.assertEqual(again, result)
        expired, _ = update(date(2026, 10, 3), result, **kwargs)
        self.assertEqual(expired['days'], {})
        self.assertEqual(expired['sources'], {})
        again, _ = update(date(2026, 10, 4), expired, **kwargs)
        self.assertEqual(again, expired)

    def test_network_error_only_does_not_republish_unchanged_snapshot(self):
        url = HOME + '/Speiseplan.pdf'
        inputs = {PRIMARY: f'<a href="{url}">Speiseplan</a>'.encode(), url: sample_pdf()}
        old, _ = update(date(2026, 9, 21), get=lambda u: inputs[u], pages=lambda: [])
        def unavailable(url):
            raise TimeoutError('offline')
        result, warnings = update(date(2026, 9, 22), old, get=unavailable, pages=lambda: [])
        self.assertEqual(result, old)
        self.assertTrue(any('nicht erreichbar' in warning for warning in warnings))

    def test_unchanged_main_does_not_rewrite_file_but_records_check(self):
        with TemporaryDirectory() as directory:
            data_path = Path(directory) / 'menu.json'
            warnings_path = Path(directory) / 'warnings.json'
            summary_path = Path(directory) / 'summary.md'
            old = {'schema': 1, 'published_at': '2026-08-10T06:00:00+00:00', 'days': {}, 'sources': {}}
            # Nonstandard formatting makes an accidental rewrite detectable.
            original = json.dumps(old, separators=(',', ':'))
            data_path.write_text(original)
            before = data_path.stat().st_mtime_ns
            with patch('scripts.update.DATA', data_path), patch('scripts.update.WARNINGS', warnings_path), \
                 patch('scripts.update.update', return_value=(old, ['Testwarnung'])), \
                 patch('sys.argv', ['update']), \
                 patch.dict('os.environ', {'GITHUB_STEP_SUMMARY': str(summary_path)}):
                self.assertEqual(main(), 0)
            self.assertEqual(data_path.read_text(), original)
            self.assertEqual(data_path.stat().st_mtime_ns, before)
            report = json.loads(warnings_path.read_text())
            self.assertFalse(report['changed'])
            self.assertIn('checked_at', report)
            self.assertEqual(report['warnings'], ['Testwarnung'])
            self.assertIn('Keine Datenänderung', summary_path.read_text())

    def test_published_json_shape(self):
        snapshot = json.loads((Path(__file__).resolve().parents[1] / 'site/data/menu.json').read_text())
        self.assertEqual(snapshot['schema'], 1)
        for day, entry in snapshot['days'].items():
            self.assertEqual(date.fromisoformat(day).isoformat(), day)
            self.assertIn(entry['source'], snapshot['sources'])
            self.assertIn(entry['status'], ('ok', 'uncertain'))
            if entry['status'] == 'ok':
                for key in ('menu_i', 'menu_ii', 'dessert'):
                    self.assertTrue(entry[key], (day, key))


if __name__ == '__main__':
    unittest.main()
