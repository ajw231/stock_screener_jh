"""Offline tests for public, actual-only collection and resumable checkpoints."""
from pathlib import Path
from datetime import datetime,timezone
from urllib.parse import urlsplit,parse_qs
from urllib.error import HTTPError, URLError
from unittest.mock import patch
import sys,tempfile,json,unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import collect_actuals as m
NOW=datetime(2026,12,4,18,tzinfo=timezone.utc)
STAMP=NOW.isoformat()
HTML='''<table class="hidden"><tr><td>4703</td></tr></table>
<table><tr><th>2021/12 IFRS연결</th><th>2025/12 IFRS연결</th><th>2026/12(E) IFRS연결</th></tr>
<tr><th>매출액</th><td title="1,234.56">1,235</td><td>2,000</td><td>999999</td></tr>
<tr><th>EPS(원)</th><td title="123.45">123</td><td>-20</td><td>999999</td></tr>
<tr><th>BPS(원)</th><td>2,000</td><td>2,500</td><td>999999</td></tr>
</table>'''
def page(t):
    return (f'<input id="hd_cmp_cd" value="{t}"><p>[기준:2026.12.03]</p>'
    '<table id="cTB11"><tr><th>주가/전일대비/수익률</th><td><strong>5,000</strong>원 / 0원 / 0%</td></tr>'
    '<tr><th>시가총액</th><td>123.4억원</td></tr></table>'
    "encparam: 'public-table-token', id: 'public-table-id'").encode()
def prices(t):
    return f'<protocol><chartdata symbol="{t}"><item data="20210129|10|20|10|15|100"/><item data="20261204|20|30|20|25|100"/></chartdata></protocol>'.encode()
class ActualTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        (self.root/'config').mkdir()
        self.tickers=['000020','005930','0004Y0']
        (self.root/'config/market-universe.json').write_text(json.dumps({'companies':[{'ticker':t} for t in self.tickers]}))
        self.calls=[]
    def fetch(self,url):
        self.calls.append(url);q=parse_qs(urlsplit(url).query);t=(q.get('cmp_cd') or q.get('symbol'))[0]
        if 'c1010001' in url:return page(t)
        if 'cF1001' in url:return HTML.encode()
        return prices(t)
    def run_collect(self,**kw):
        return m.collect(self.root,fetcher=kw.pop('fetcher',self.fetch),workers=1,interval=0,now=NOW,**kw)
    def saved(self):return json.loads((self.root/'config/market-actuals.json').read_text(encoding='utf-8'))
    def test_actual_columns_precision_units_and_no_estimates(self):
        rows=m.parse_actual_table(HTML,'005930','2026-12-05',STAMP)
        self.assertEqual([r['year'] for r in rows],[2021,2025])
        self.assertEqual(rows[0]['revenue'],123456000000)
        self.assertEqual(rows[0]['eps'],123.45)
        self.assertEqual(rows[1]['eps'],-20)
        self.assertNotIn('999999',json.dumps(rows))
        self.assertTrue(all(r['status']=='actual' and r['basis']=='CFS' for r in rows))
    def test_quote_requires_explicit_date_and_units(self):
        raw=page('005930').decode();q=m.parse_quote_page(raw,'005930','2026-12-05',STAMP)
        self.assertEqual(q['marketCap'],12340000000);self.assertEqual(q['price'],5000)
        self.assertEqual(q['asOf'],'2026-12-03')
        for body in [raw.replace('억원','백만원'),raw.replace('2026.12.03','2027.12.03'),'<html>Unavailable</html>']:
            with self.assertRaises(m.PublicDataError):m.parse_quote_page(body,'005930','2026-12-05',STAMP)
    def test_explicitly_empty_source_is_recorded_without_erasing_previously_collected_actuals(self):
        empty='<table><tr><th>주요재무정보</th><th>연간</th></tr><tr><th></th><th></th></tr><tr><th>EPS(원)</th><td></td><td></td></tr><tr><th>BPS(원)</th><td></td><td></td></tr></table>'
        self.assertEqual(m.parse_actual_table(empty,'005930','2026-12-05',STAMP),[])
        with self.assertRaises(m.PublicDataError):m.parse_actual_table('<html>Error</html>','005930','2026-12-05',STAMP)
        with self.assertRaises(m.PublicDataError):m.parse_actual_table(empty.replace('<td></td>','<td>0</td>',1),'005930','2026-12-05',STAMP)
        self.run_collect();before=self.saved()
        for entry in before['ledger'].values():entry['annual']['date']='2026-12-01'
        (self.root/'config/market-actuals.json').write_text(json.dumps(before),encoding='utf-8')
        result=self.run_collect(fetcher=lambda url:empty.encode() if 'cF1001' in url else self.fetch(url))
        self.assertEqual(result['noAnnualDataCompanies'],3);self.assertEqual(result['pendingCompanies'],0)
        for ticker,bundle in before['bundles'].items():self.assertEqual(self.saved()['bundles'][ticker]['annual'],bundle['annual'])
        self.run_collect(fetcher=lambda _:self.fail('confirmed absence is not retried on the same day'))
    def test_new_listing_blank_years_preserve_metric_column_positions(self):
        body=HTML.replace('<th>2021/12 IFRS연결</th>','<th></th>').replace('<th>2025/12 IFRS연결</th>','<th></th><th>2025/12 IFRS연결</th>')
        body=body.replace('<td>2,000</td><td>999999</td>','<td></td><td>2,000</td><td>999999</td>')
        body=body.replace('<td>-20</td>','<td></td><td>-20</td>').replace('<td>2,500</td>','<td></td><td>2,500</td>')
        rows=m.parse_actual_table(body,'0126Z0','2026-12-05',STAMP)
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['year'],2025)
        self.assertEqual(rows[0]['eps'],-20);self.assertEqual(rows[0]['bps'],2500)
    def test_duplicate_period_missing_unit_label_and_unknown_basis_rejected(self):
        for raw in [HTML.replace('2021/12','2025/12'),HTML.replace('EPS(원)','EPS(달러)'),HTML.replace('IFRS연결','')]:
            with self.assertRaises(m.PublicDataError):m.parse_actual_table(raw,'005930','2026-12-05',STAMP)
    def test_all_issuers_same_process_and_same_day_resume_no_network(self):
        result=self.run_collect()
        self.assertEqual(result['expectedCompanies'],3);self.assertEqual(result['quoteCompanies'],3)
        self.assertEqual(result['pendingCompanies'],0);self.assertEqual(len(self.calls),9)
        self.assertEqual(set(self.saved()['bundles']),set(self.tickers))
        for b in self.saved()['bundles'].values():
            self.assertEqual(b['prices'][0]['date'],'2021-01-29');self.assertNotIn('forecasts',b)
        self.run_collect(fetcher=lambda _:self.fail('fresh components should not be fetched'))
    def test_limit_resumes_unvisited_first_and_preserves_components_on_error(self):
        self.run_collect(limit=1);first=set(self.saved()['bundles'])
        self.run_collect(limit=1);self.assertEqual(len(set(self.saved()['bundles'])-first),1)
        self.run_collect()
        data=self.saved()
        for entry in data['ledger'].values():entry['annual']['date']='2026-12-01'
        (self.root/'config/market-actuals.json').write_text(json.dumps(data),encoding='utf-8')
        result=self.run_collect(fetcher=lambda url: (_ for _ in ()).throw(RuntimeError('network')))
        self.assertEqual(result['pendingCompanies'],3)
        self.assertEqual(self.saved()['bundles'],data['bundles'])
    def test_zero_budget_and_access_block_do_not_fabricate_coverage(self):
        result=self.run_collect(max_seconds=0)
        self.assertEqual(result['attemptedCompanies'],0);self.assertEqual(result['pendingCompanies'],3)
        calls=[]
        def denied(url):
            calls.append(url);raise HTTPError(url,403,'blocked',{},None)
        result=self.run_collect(fetcher=denied)
        self.assertEqual(len(calls),1);self.assertEqual(result['annualCompanies'],0)
    def test_wrong_ticker_page_is_rejected(self):
        result=self.run_collect(fetcher=lambda url:page('999999') if 'c1010001' in url else self.fetch(url))
        self.assertEqual(result['annualCompanies'],0);self.assertEqual(result['quoteCompanies'],0)
    def test_proxy_access_denial_stops_without_retry_or_bypass(self):
        calls=[]
        def denied(url):
            calls.append(url);raise URLError('Tunnel connection failed: 403 Forbidden')
        result=self.run_collect(fetcher=denied)
        self.assertEqual(len(calls),1);self.assertEqual(result['annualCompanies'],0)
if __name__=='__main__':unittest.main()

