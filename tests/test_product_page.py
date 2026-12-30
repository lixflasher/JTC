"""Domestic product links identify a page, not an ordering code."""
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import catalog


class ProductPageTests(unittest.TestCase):
    url="https://item.szlcsc.com/26547.html"

    def fixture(self,**changes):
        product={"@type":"Product","url":self.url,"sku":"C25804","mpn":"TEST-1002",
                 "brand":{"name":"Sample"}}
        product.update(changes)
        graph=json.dumps({"@graph":[{"@type":"WebSite"},product,{"@type":"BreadcrumbList"}]})
        return (f'<link rel="canonical" href="{self.url}"><script type="application/ld+json">{graph}</script>'
                '<script>{"productCode":"C999"}</script><dl><dt>商品编号</dt><dd title="C25804">C25804</dd>'
                '<dt>商品型号</dt><dd title="TEST-1002">TEST-1002</dd>'
                '<dt>商品封装</dt><dd title="0603">0603</dd></dl>').encode()

    def test_fetch_uses_only_the_fixed_https_page_and_discards_recommendations(self):
        with patch.object(catalog,"build_opener") as opener:
            client=opener.return_value
            client.open.return_value=io.BytesIO(self.fixture())
            item=catalog.resolve_item("26547")
            req=client.open.call_args.args[0]
            self.assertEqual(req.full_url,self.url)
            self.assertIsNone(req.get_header("Cookie"))
            self.assertEqual(item,dict(code="C25804",model="TEST-1002",maker="Sample",package="0603"))
            self.assertIsNone(opener.call_args.args[0].redirect_request(req,None,302,"",{},"https://example.com"))

    def test_untrusted_url_and_unexpected_ids_never_reach_the_network(self):
        with patch.object(catalog,"build_opener") as opener:
            for bad in ("-1","0","001","1/2","２","1?a","C26547","1#x",self.url,42,None,"1"*13,"..\u005c"):
                with self.subTest(bad=bad),self.assertRaises(ValueError):
                    catalog.resolve_item(bad)
            opener.assert_not_called()

    def test_refuse_mismatched_or_ambiguous_identity_and_excessive_downloads(self):
        source=self.fixture()
        for raw in (self.fixture(sku="C99"),self.fixture(mpn="DIFFERENT"),self.fixture(url=self.url+"?q"),
                    source.replace(b"/26547.html",b"/26548.html",1),source.replace(b'title="C25804"',b'title="C1"'),
                    source+source,b"<html>login</html>",b"\xff",source+b"."*2_000_001):
            with self.subTest(size=len(raw)),patch.object(catalog,"build_opener") as opener:
                opener.return_value.open.return_value=io.BytesIO(raw)
                with self.assertRaisesRegex(ValueError,"商品编号"):
                    catalog.resolve_item("26547")

    def test_rate_limit_or_denial_never_follows_redirect_or_retries(self):
        for status in (302,403,404,429,503):
            with self.subTest(status=status),patch.object(catalog,"build_opener") as opener:
                request=opener.return_value.open
                request.side_effect=HTTPError(self.url,status,"test",None,None)
                with self.assertRaisesRegex(ValueError,"商品编号"):
                    catalog.resolve_item("26547")
                self.assertEqual(request.call_count,1)
